"""Giọng nói → chữ bằng faster-whisper (GPU nếu có).

Ba lớp bảo vệ chất lượng:
- CHÍNH XÁC: large-v3, beam search, khoá ngôn ngữ cả video, lọc câu bịa và câu model không chắc.
- ĐẦY ĐỦ: sau lượt chính, dò các đoạn có tiếng người (VAD) mà chưa có phụ đề và nhận dạng lại
  riêng từng đoạn; báo tỉ lệ phủ.
- RÕ RÀNG: chia dòng theo mốc thời gian từng chữ (xem subtitle_format).
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from app.services import gpu
from app.services.common import (
    CancelToken, ProgressFn, StatusFn, UserError, no_progress, no_status,
)
from app.services.speech_coverage import SAMPLE_RATE, Interval, insert_rescued, speech_regions, uncovered
from app.services.srt_writer import Segment
from app.services.subtitle_format import Word, split_long_segment

# KHÔNG dùng initial_prompt: thử trên video thật, ở đoạn nhạc không lời Whisper in lại chính
# câu gợi ý thành phụ đề ("并 / 带有标点 / 符 / 号。"). Chữ phồn thể được đổi sang giản thể sau.
_GPU_ERROR_HINTS = ("cuda", "cublas", "cudnn", "dll", "gpu", "device")

WHISPER_MODELS = {
    "large-v3": "Systran/faster-whisper-large-v3",
    "large-v3-turbo": "mobiuslabsgmbh/faster-whisper-large-v3-turbo",
    "medium": "Systran/faster-whisper-medium",
}
DEFAULT_MODEL = "large-v3"
MAX_RESCUE_CLIPS = 60  # giới hạn số đoạn nhận dạng bù để video dài không chạy quá lâu


@dataclass(frozen=True)
class ModelChoice:
    name: str
    device: str        # "cuda" | "cpu"
    compute_type: str  # "float16" | "int8_float16" | "int8"

    @property
    def repo_id(self) -> str:
        return WHISPER_MODELS[self.name]

    @property
    def label(self) -> str:
        where = "GPU" if self.device == "cuda" else "CPU"
        return f"Whisper {self.name} ({where}, {self.compute_type})"


def choose_model(cuda_devices: int, vram_mb: int | None, wanted: str = DEFAULT_MODEL) -> ModelChoice:
    """Model người dùng chọn, cách chạy theo VRAM. RTX 3060 12 GB → float16."""
    name = wanted if wanted in WHISPER_MODELS else DEFAULT_MODEL
    if cuda_devices > 0:
        if vram_mb is None or vram_mb >= 8000:
            return ModelChoice(name, "cuda", "float16")
        if vram_mb >= 4500:
            return ModelChoice(name, "cuda", "int8_float16")
        return ModelChoice("medium", "cuda", "int8_float16")
    return ModelChoice("medium" if name == "large-v3" else name, "cpu", "int8")


@dataclass
class Transcript:
    language: str
    segments: list[Segment] = field(default_factory=list)
    speech: list[Interval] = field(default_factory=list)  # các đoạn có tiếng người (để tính độ phủ)
    rescued: int = 0                # số dòng tìm thêm được ở lượt quét bù


class Transcriber(Protocol):
    def transcribe(self, wav: Path, language: str | None = None, model: str = DEFAULT_MODEL,
                   on_progress: ProgressFn = no_progress, on_status: StatusFn = no_status,
                   cancel: CancelToken | None = None) -> Transcript: ...


class WhisperTranscriber:
    """Giữ model trong bộ nhớ giữa các lần chạy để lần sau nhanh hơn."""

    def __init__(self, models_dir: Path) -> None:
        self._models_dir = models_dir
        self._lock = threading.Lock()
        self._model = None
        self._loaded: ModelChoice | None = None

    # ---------- public ----------
    def transcribe(self, wav: Path, language: str | None = None, model: str = DEFAULT_MODEL,
                   on_progress: ProgressFn = no_progress, on_status: StatusFn = no_status,
                   cancel: CancelToken | None = None) -> Transcript:
        cancel = cancel or CancelToken()
        with self._lock:
            choice = choose_model(gpu.cuda_device_count(), gpu.nvidia_vram_mb(), model)
            if self._loaded is not None and self._loaded.name == choice.name:
                choice = self._loaded  # giữ cách chạy đang dùng (có thể đã chuyển sang CPU)
            try:
                return self._run(choice, wav, language, on_progress, on_status, cancel)
            except UserError:
                raise
            except Exception as exc:
                if choice.device != "cuda" or not _looks_like_gpu_error(exc):
                    raise UserError(f"Lỗi nhận dạng giọng nói.\nChi tiết: {exc}") from exc
                on_status(f"GPU lỗi ({exc}). Chuyển sang CPU — sẽ chậm hơn nhiều.")
                self._model = None
                self._loaded = None
                cpu_choice = ModelChoice(choice.name, "cpu", "int8")  # dùng lại file model đã tải
                return self._run(cpu_choice, wav, language, on_progress, on_status, cancel)

    # ---------- internal ----------
    def _run(self, choice: ModelChoice, wav: Path, language: str | None, on_progress: ProgressFn,
             on_status: StatusFn, cancel: CancelToken) -> Transcript:
        model = self._load(choice, on_progress, on_status, cancel)
        on_progress(None)
        audio = load_wav16k(wav)
        total = len(audio) / SAMPLE_RATE
        if language is None:
            # Nhận diện một lần rồi khoá cho cả video (video Douyin vẫn có thể thoại tiếng Anh)
            language, prob, _ = model.detect_language(audio)
            on_status(f"Ngôn ngữ nhận diện: {language} (độ chắc {prob:.0%})")
        on_status(f"Nhận dạng bằng {choice.label}…")

        def main_progress(t: float) -> None:
            if total:
                on_progress(min(90.0, t * 90 / total))

        segments = self._recognize(model, audio, language, 0.0, False, main_progress, cancel)

        # ---- ĐẦY ĐỦ: tìm chỗ có tiếng người mà chưa có phụ đề ----
        on_status("Kiểm tra độ đầy đủ: dò các đoạn có tiếng người…")
        regions = speech_regions(audio)
        holes = uncovered(regions, segments)[:MAX_RESCUE_CLIPS]
        rescued: list[Segment] = []
        if holes:
            on_status(f"Có {len(holes)} đoạn có tiếng người chưa có phụ đề → nhận dạng lại riêng từng đoạn…")
            for i, (start, end) in enumerate(holes):
                cancel.check()
                a = max(0.0, start - 0.3)
                b = min(total, max(end + 0.3, a + 1.5))  # đoạn quá ngắn thì Whisper dễ bịa
                clip = audio[int(a * SAMPLE_RATE):int(b * SAMPLE_RATE)]
                rescued.extend(self._recognize(model, clip, language, a, True, lambda _: None, cancel))
                on_progress(90 + 10 * (i + 1) / len(holes))
        before = len(segments)
        segments = insert_rescued(segments, rescued)
        added = len(segments) - before
        if holes:
            on_status(f"Lượt quét bù tìm thêm được {added} dòng.")
        on_progress(100.0)

        if language == "zh":
            segments = to_simplified_chinese(segments)
        return Transcript(language=language or "und", segments=segments, speech=regions, rescued=added)

    @staticmethod
    def _recognize(model, audio, language: str, offset: float, strict: bool,
                   progress, cancel: CancelToken) -> list[Segment]:
        # Chọn theo thử nghiệm trên video hoạt hình thật (nhạc nền + câu cảm thán ngắn), mỗi
        # cấu hình chạy 2 lần:
        # - vad_filter gộp cả đoạn 40 giây, mất gần hết lời thoại → tắt (VAD chỉ dùng để
        #   KIỂM TRA độ phủ, xem speech_coverage).
        # - temperature dự phòng (lấy mẫu ngẫu nhiên) cho kết quả khác nhau mỗi lần → không dùng.
        # - temperature=0: bắt đủ 16/16 câu, 2 lần y hệt nhau.
        segments_iter, _ = model.transcribe(
            audio,
            language=language,
            beam_size=5,
            temperature=0.0,
            vad_filter=False,
            word_timestamps=True,
            condition_on_previous_text=False,  # tránh Whisper lặp câu vô hạn
        )
        result: list[Segment] = []
        for seg in segments_iter:
            cancel.check()
            progress(seg.end)
            if is_hallucination(seg.text, strict) or is_unreliable(
                    seg.avg_logprob, seg.no_speech_prob, seg.compression_ratio, strict):
                continue
            words = [Word(w.start + offset, w.end + offset, w.word) for w in (seg.words or [])]
            result.extend(split_long_segment(Segment(seg.start + offset, seg.end + offset, seg.text), words))
        return result

    def _load(self, choice: ModelChoice, on_progress: ProgressFn, on_status: StatusFn, cancel: CancelToken):
        if self._model is not None and self._loaded == choice:
            return self._model
        self._model = None  # giải phóng VRAM của model cũ trước khi nạp model mới
        local_dir = self._ensure_model_files(choice, on_progress, on_status, cancel)
        on_status(f"Nạp {choice.label} vào bộ nhớ…")
        on_progress(None)
        gpu.register_nvidia_dlls()
        from faster_whisper import WhisperModel
        self._model = WhisperModel(str(local_dir), device=choice.device, compute_type=choice.compute_type)
        self._loaded = choice
        return self._model

    def _ensure_model_files(self, choice: ModelChoice, on_progress: ProgressFn, on_status: StatusFn,
                            cancel: CancelToken) -> Path:
        local_dir = self._models_dir / f"faster-whisper-{choice.name}"
        marker = local_dir / ".download-complete"
        if marker.is_file():
            return local_dir
        from huggingface_hub import HfApi, snapshot_download

        local_dir.mkdir(parents=True, exist_ok=True)
        try:
            info = HfApi().model_info(choice.repo_id, files_metadata=True)
            total = sum((s.size or 0) for s in info.siblings or [])
        except Exception:
            total = 0
        size_text = f"~{total / 1e9:.1f} GB" if total else "vài GB"
        on_status(f"Lần đầu dùng: đang tải model {choice.name} ({size_text}). Chỉ tải một lần.")

        result: dict[str, BaseException | None] = {"error": None}

        def worker() -> None:
            try:
                snapshot_download(choice.repo_id, local_dir=str(local_dir))
            except BaseException as exc:  # chuyển lỗi về luồng chính
                result["error"] = exc

        thread = threading.Thread(target=worker, daemon=True, name="model-download")
        thread.start()
        while thread.is_alive():
            # Không dừng được snapshot_download giữa chừng; lần sau sẽ tải tiếp phần còn lại
            cancel.check()
            if total:
                on_progress(min(99.0, _folder_size(local_dir) * 100 / total))
            else:
                on_progress(None)
            time.sleep(0.5)
        if result["error"] is not None:
            raise UserError(f"Không tải được model Whisper — kiểm tra mạng rồi thử lại.\n"
                            f"Chi tiết: {result['error']}") from result["error"]
        marker.write_text("ok", encoding="utf-8")
        on_progress(100.0)
        return local_dir


# ======================= CHÍNH XÁC: lọc câu bịa / câu không chắc =======================
# Câu Whisper hay "bịa" ra ở đoạn nhạc/im lặng (học từ phụ đề YouTube)
_HALLUCINATIONS = (
    "请不吝点赞", "订阅 转发", "打赏支持", "明镜与点点", "字幕由", "字幕志愿者",
    "带有标点", "标点符号", "以下是普通话", "简体中文",  # Whisper đọc lại câu gợi ý cũ
    "amara.org", "thanks for watching", "thank you for watching", "please subscribe",
)
# Chỉ áp dụng ở lượt quét bù (đoạn ngắn, dễ bịa câu kết video); lượt chính vẫn giữ nếu thật sự nói
_HALLUCINATIONS_STRICT = ("谢谢观看", "感谢观看", "谢谢收看", "订阅", "点赞", "关注", "thank you.")

_REPEATED_CHAR = re.compile(r"(.)\1{9,}")          # "Aaaaaaaaaaaa…"
_REPEATED_PHRASE = re.compile(r"(.{2,20}?)\1{5,}")  # cụm lặp quá 6 lần liền


def is_hallucination(text: str, strict: bool = False) -> bool:
    low = text.strip().lower()
    if not low or any(h in low for h in _HALLUCINATIONS):
        return True
    if strict and any(h in low for h in _HALLUCINATIONS_STRICT):
        return True
    compact = low.replace(" ", "")
    return bool(_REPEATED_CHAR.search(compact) or _REPEATED_PHRASE.search(compact))


def is_unreliable(avg_logprob: float, no_speech_prob: float, compression_ratio: float,
                  strict: bool = False) -> bool:
    """Câu model tự đánh giá là không chắc.

    Lượt chính: quy tắc gốc của Whisper (nhiều khả năng không có tiếng nói VÀ độ tin thấp).
    Lượt quét bù: chặt hơn, vì đoạn bù ngắn và không có ngữ cảnh.
    """
    if no_speech_prob > 0.6 and avg_logprob < -1.0:
        return True
    if strict:
        # Đo trên video thật: câu thật nói chồng lên nhạc có no_speech ~0,7 nhưng logprob ~-0,4
        # → không loại chỉ vì no_speech cao.
        return (avg_logprob < -0.8 or (no_speech_prob > 0.6 and avg_logprob < -0.5)
                or compression_ratio > 2.4)
    return False


def to_simplified_chinese(segments: list[Segment]) -> list[Segment]:
    """Whisper hay trộn chữ phồn thể (爺, 這…) → đổi hết sang giản thể cho thống nhất."""
    from opencc import OpenCC

    converter = OpenCC("t2s")
    return [Segment(s.start, s.end, converter.convert(s.text)) for s in segments]


def load_wav16k(path: Path):
    """Đọc WAV 16 kHz mono PCM16 (do AudioService tạo) thành mảng float32 cho Whisper.

    Tự đọc thay vì để faster-whisper giải mã bằng PyAV — tránh lỗi lệch phiên bản PyAV.
    """
    import wave

    import numpy as np

    with wave.open(str(path), "rb") as wf:
        if wf.getframerate() != 16000 or wf.getnchannels() != 1 or wf.getsampwidth() != 2:
            raise UserError("File âm thanh tạm không đúng định dạng 16 kHz mono 16-bit.")
        frames = wf.readframes(wf.getnframes())
    return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0


def _folder_size(folder: Path) -> int:
    total = 0
    for path in folder.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            pass
    return total


def _looks_like_gpu_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(hint in text for hint in _GPU_ERROR_HINTS)
