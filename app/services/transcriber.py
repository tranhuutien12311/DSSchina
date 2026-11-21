"""Giọng nói → chữ bằng faster-whisper (GPU nếu có)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from app.services import gpu
from app.services.common import (
    CancelToken, ProgressFn, StatusFn, UserError, no_progress, no_status,
)
from app.services.srt_writer import Segment

# Gợi ý cho Whisper viết chữ Trung giản thể và có dấu câu
_ZH_PROMPT = "以下是普通话的句子，使用简体中文，并带有标点符号。"
_GPU_ERROR_HINTS = ("cuda", "cublas", "cudnn", "dll", "gpu", "device")


@dataclass(frozen=True)
class ModelChoice:
    name: str
    device: str        # "cuda" | "cpu"
    compute_type: str  # "float16" | "int8_float16" | "int8"

    @property
    def repo_id(self) -> str:
        return f"Systran/faster-whisper-{self.name}"

    @property
    def label(self) -> str:
        where = "GPU" if self.device == "cuda" else "CPU"
        return f"Whisper {self.name} ({where}, {self.compute_type})"


def choose_model(cuda_devices: int, vram_mb: int | None) -> ModelChoice:
    """Chọn model theo VRAM. RTX 3060 12 GB → large-v3 float16."""
    if cuda_devices > 0:
        if vram_mb is None or vram_mb >= 8000:
            return ModelChoice("large-v3", "cuda", "float16")
        if vram_mb >= 4500:
            return ModelChoice("large-v3", "cuda", "int8_float16")
        return ModelChoice("medium", "cuda", "int8_float16")
    return ModelChoice("medium", "cpu", "int8")


@dataclass
class Transcript:
    language: str
    segments: list[Segment] = field(default_factory=list)


class Transcriber(Protocol):
    def transcribe(self, wav: Path, language: str | None = None, on_progress: ProgressFn = no_progress,
                   on_status: StatusFn = no_status, cancel: CancelToken | None = None) -> Transcript: ...


class WhisperTranscriber:
    """Giữ model trong bộ nhớ giữa các lần chạy để lần sau nhanh hơn."""

    def __init__(self, models_dir: Path) -> None:
        self._models_dir = models_dir
        self._lock = threading.Lock()
        self._model = None
        self._loaded: ModelChoice | None = None

    # ---------- public ----------
    def transcribe(self, wav: Path, language: str | None = None, on_progress: ProgressFn = no_progress,
                   on_status: StatusFn = no_status, cancel: CancelToken | None = None) -> Transcript:
        cancel = cancel or CancelToken()
        with self._lock:
            choice = self._loaded or choose_model(gpu.cuda_device_count(), gpu.nvidia_vram_mb())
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
        on_status(f"Nhận dạng bằng {choice.label}…")
        on_progress(None)
        segments_iter, info = model.transcribe(
            load_wav16k(wav),
            language=language,
            initial_prompt=_ZH_PROMPT if language == "zh" else None,
            beam_size=5,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 500},
            condition_on_previous_text=False,  # tránh Whisper lặp câu vô hạn
        )
        duration = float(info.duration or 0)
        segments: list[Segment] = []
        for seg in segments_iter:
            cancel.check()
            segments.append(Segment(seg.start, seg.end, seg.text))
            if duration:
                on_progress(min(100.0, seg.end * 100 / duration))
        on_progress(100.0)
        return Transcript(language=info.language or language or "und", segments=segments)

    def _load(self, choice: ModelChoice, on_progress: ProgressFn, on_status: StatusFn, cancel: CancelToken):
        if self._model is not None and self._loaded == choice:
            return self._model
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
