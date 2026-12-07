"""Cổng duy nhất giao diện dùng để ra lệnh cho app (UI → core → services)."""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QObject, QThreadPool, Signal

from app import paths
from app.config.settings import Settings, SettingsStore
from app.core.job import JobOptions, JobResult
from app.core.pipeline import Services, run_job
from app.core.tasks import Task, TaskFn
from app.services import browser, translator, updater
from app.services.audio import AudioService
from app.services.common import ERR_EDGE_DECRYPT, ERR_EDGE_LOCKED, Cancelled, UserError
from app.services.downloader import CookieConfig, YtDlpDownloader
from app.services.ffmpeg import FfmpegManager
from app.services.media_file import as_local_media, file_dialog_filter, is_audio_only, is_subtitle
from app.services.platform import Platform, detect_platform, extract_url
from app.services.srt_writer import Segment, parse_srt
from app.services.subtitle_format import check_quality
from app.services.transcriber import WhisperTranscriber
from app.services.translator.cast import cast_path_for, load_cast

__all__ = ["AppController", "Source", "Segment", "ERR_EDGE_LOCKED", "ERR_EDGE_DECRYPT"]  # UI chỉ dùng các tên này


@dataclass(frozen=True)
class Source:
    """Nguồn người dùng đưa vào: link, hoặc file video / âm thanh / phụ đề trên máy."""

    url: str = ""
    platform: Platform | None = None
    local_file: Path | None = None

    @property
    def is_local(self) -> bool:
        return self.local_file is not None

    @property
    def is_subtitle(self) -> bool:
        return self.local_file is not None and is_subtitle(self.local_file)

    @property
    def is_valid(self) -> bool:
        return self.is_local or self.platform is not None

    @property
    def label(self) -> str:
        if self.local_file is not None:
            if self.is_subtitle:
                kind = "File phụ đề (chỉ dịch)"
            elif is_audio_only(self.local_file):
                kind = "File âm thanh"
            else:
                kind = "File video"
            return f"{kind} trên máy: {self.local_file.name}"
        return self.platform.value if self.platform else ""


class AppController(QObject):
    busy_changed = Signal(bool)
    step = Signal(str)
    progress = Signal(float)          # 0–100, hoặc -1 = chưa biết tổng
    log = Signal(str)
    job_finished = Signal(object)     # JobResult
    task_failed = Signal(str, str, str, str)  # tiêu đề, nội dung, chi tiết kỹ thuật, mã lỗi
    task_cancelled = Signal()
    info = Signal(str, str)           # tiêu đề, nội dung
    ffmpeg_changed = Signal(bool)
    key_checked = Signal(str, bool, str, str)  # bộ dịch, hợp lệ?, model, lời báo

    def __init__(self, store: SettingsStore | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._store = store or SettingsStore()
        self.settings: Settings = self._store.load()
        ffmpeg = FfmpegManager(paths.bin_dir())
        self._services = Services(
            ffmpeg=ffmpeg,
            downloader=YtDlpDownloader(ffmpeg),
            audio=AudioService(ffmpeg),
            transcriber=WhisperTranscriber(paths.models_dir()),
        )
        # 1 luồng = hàng đợi tuần tự; sau này dán nhiều link chỉ cần đưa thêm Task vào đây
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        # Việc nhỏ chạy song song với tác vụ chính (kiểm tra key…)
        self._aux_pool = QThreadPool(self)
        self._aux_pool.setMaxThreadCount(1)
        self._current: Task | None = None
        self._aux_tasks: set[Task] = set()

    # ---------- trạng thái ----------
    @property
    def busy(self) -> bool:
        return self._current is not None

    def has_ffmpeg(self) -> bool:
        return self._services.ffmpeg.find() is not None

    def downloader_version(self) -> str:
        return self._services.downloader.version()

    def save_settings(self) -> None:
        self._store.save(self.settings)

    @staticmethod
    def analyze_source(text: str) -> Source:
        """Nhận diện nội dung ô nguồn: file trên máy, link Douyin/TikTok, hay không hợp lệ."""
        local = as_local_media(text)
        if local is not None:
            return Source(local_file=local)
        url = extract_url(text)
        return Source(url=url or "", platform=detect_platform(url) if url else None)

    @classmethod
    def analyze_sources(cls, text: str) -> list[Source]:
        """Như analyze_source, nhưng nhận được nhiều file dạng "C:\a.mp4" "C:\b.mp4"
        (kiểu Windows "Copy as path", hoặc khi kéo thả / chọn nhiều file)."""
        quoted = re.findall(r'"([^"]+)"', text)
        if len(quoted) >= 2:
            sources = [cls.analyze_source(q) for q in quoted]
            return sources if all(s.is_local for s in sources) else [Source()]
        return [cls.analyze_source(text)]

    @staticmethod
    def join_paths(paths: list[str]) -> str:
        """Ghép nhiều đường dẫn thành một chuỗi mà analyze_sources đọc lại được."""
        return str(Path(paths[0])) if len(paths) == 1 else " ".join(f'"{Path(p)}"' for p in paths)

    @staticmethod
    def read_subtitles(path: Path) -> tuple[list[Segment], list[str]]:
        """Đọc file .srt để xem trước, kèm danh sách dòng cần xem lại."""
        segments = parse_srt(path.read_text(encoding="utf-8-sig", errors="replace"))
        return segments, check_quality(segments)

    @staticmethod
    def speaker_labels(subtitle: Path, segments: list[Segment]) -> list[str] | None:
        """Nhãn "Ngưu Đa → Chị Bưu" cho từng dòng, lấy từ file .nhan-vat.json cạnh phụ đề (nếu có)."""
        cast = load_cast(cast_path_for(subtitle))
        if cast is None or not cast.lines:
            return None
        labels = []
        for seg in segments:
            line = min(cast.lines, key=lambda l: abs(l.start - seg.start))
            if abs(line.start - seg.start) > 0.3:
                labels.append("")
                continue
            who, to = cast.label(line.speaker), cast.label(line.listener)
            labels.append(f"{who} → {to}" if who and to else who or "?")
        return labels

    @staticmethod
    def ordered_languages(codes: list[str]) -> list[str]:
        return translator.languages.ordered(codes)

    @staticmethod
    def language_label(code: str) -> str:
        return translator.languages.label(code)

    @staticmethod
    def media_file_filter() -> str:
        return file_dialog_filter()

    def translation_config(self) -> translator.TranslationConfig:
        s = self.settings
        return translator.TranslationConfig(provider=s.translator, api_key=s.api_key(s.translator),
                                            model=s.model(s.translator), glossary=s.glossary)

    # ---------- lệnh ----------
    def start_job(self, text: str, close_edge_first: bool = False) -> str | None:
        """Bắt đầu theo lựa chọn trong self.settings. Trả về lời nhắc nếu chưa chạy được.

        `close_edge_first`: đóng Edge trước khi tải (khi Edge đang khoá file cookie).
        """
        if self.busy:
            return "Đang có tác vụ chạy, hãy chờ xong hoặc bấm Huỷ."
        sources = self.analyze_sources(text)
        source = sources[0]
        if not all(src.is_valid for src in sources):
            if source.url:
                return "Link này không phải Douyin hoặc TikTok."
            return "Hãy dán link Douyin/TikTok, hoặc chọn / kéo thả file video hoặc .srt trên máy."
        s = self.settings
        translating = s.want_srt or source.is_subtitle  # chỉ dịch khi có phụ đề
        options = JobOptions(
            # Mọi kết quả vào thư mục "Lưu vào", mỗi video một thư mục con (người dùng chọn 2026-11-23)
            output_dir=Path(s.output_dir), folder_per_video=True,
            url=source.url, platform=source.platform, local_file=source.local_file,
            want_mp4=s.want_mp4 and not source.is_local,
            want_mp3=s.want_mp3 and not source.is_subtitle,
            want_srt=s.want_srt and not source.is_subtitle,
            quality=s.quality, mp3_bitrate_kbps=s.mp3_bitrate_kbps,
            cookies=CookieConfig(s.cookie_source, s.cookies_file),
            translate_to=tuple(s.translate_to) if translating else (),
            translation=self.translation_config(),
            whisper_model=s.whisper_model, zh_style=s.zh_subtitle_style, cast_audio=s.cast_audio,
        )
        problem = options.validate()
        if problem:
            return problem
        if (s.cookie_source == "file" and source.platform is Platform.DOUYIN
                and not Path(s.cookies_file).is_file()):
            return "Chưa chọn file cookies.txt hợp lệ trong Cài đặt."
        self.save_settings()

        if len(sources) > 1:
            all_options = [replace(options, local_file=src.local_file) for src in sources]
            self.save_settings()
            self._submit(lambda rep, cancel: self._run_many(all_options, rep, cancel), "Xử lý thất bại")
            return None

        def work(rep, cancel):
            if close_edge_first:
                rep.step("Đang đóng Edge để đọc cookie")
                rep.progress(None)
                browser.close_edge(cancel)
            return run_job(options, self._services, rep, cancel)

        self._submit(work, "Xử lý thất bại")
        return None

    def cancel(self) -> None:
        if self._current is not None:
            self._current.cancel_token.cancel()
            self.log.emit("Đang huỷ…")

    def install_ffmpeg(self) -> None:
        def work(rep, cancel):
            rep.step("Đang tải ffmpeg (~150 MB, chỉ tải một lần)")
            folder = self._services.ffmpeg.install(rep.progress, cancel)
            return ("Đã có ffmpeg", f"Đã cài ffmpeg vào:\n{folder}")

        self._submit(work, "Không tải được ffmpeg", tool=True)

    def update_downloader(self) -> None:
        def work(rep, cancel):
            rep.step("Đang cập nhật bộ tải yt-dlp")
            rep.progress(None)
            before, after = updater.update_ytdlp()
            if before == after:
                return ("Cập nhật bộ tải", f"Bộ tải đã là bản mới nhất ({after}).")
            return ("Cập nhật bộ tải",
                    f"Đã cập nhật yt-dlp: {before} → {after}.\nHãy đóng và mở lại app để dùng bản mới.")

        self._submit(work, "Cập nhật thất bại", tool=True)

    def check_key(self, provider: str, api_key: str, model: str = "") -> None:
        """Kiểm tra key ở luồng nền; kết quả qua tín hiệu key_checked."""
        task = Task(lambda rep, cancel: translator.check_key(provider, api_key, model))
        task.signals.finished.connect(lambda res: self._aux_done(task, provider, True, *res))
        task.signals.failed.connect(lambda msg, detail, code: self._aux_done(task, provider, False, "", msg))
        self._aux_tasks.add(task)  # giữ tham chiếu tới khi xong
        self._aux_pool.start(task)

    # ---------- nội bộ ----------
    def _run_many(self, all_options: list[JobOptions], rep, cancel) -> JobResult:
        """Hàng đợi nhiều file: lần lượt từng file; file lỗi thì ghi chú và làm tiếp file sau."""
        total = JobResult(output_dir=all_options[0].output_dir)  # thư mục chung chứa các thư mục con
        for i, opts in enumerate(all_options, start=1):
            assert opts.local_file is not None
            prefixed = _PrefixReporter(rep, f"[{i}/{len(all_options)}] ")
            prefixed.step(f"Bắt đầu {opts.local_file.name}")
            try:
                one = run_job(opts, self._services, prefixed, cancel)
            except Cancelled:
                raise
            except UserError as exc:
                total.notes.append(f"{opts.local_file.name}: lỗi — {exc}")
                rep.log(f"✗ {opts.local_file.name}: {exc}")
                continue
            total.files.extend(one.files)
            total.subtitles.extend(one.subtitles)
            total.notes.extend(f"{opts.local_file.name}: {n}" for n in one.notes)
        return total

    def _aux_done(self, task: Task, provider: str, ok: bool, model: str, message: str) -> None:
        self._aux_tasks.discard(task)
        self.key_checked.emit(provider, ok, model, message)

    def _submit(self, fn: TaskFn, fail_title: str, tool: bool = False) -> None:
        task = Task(fn)
        sig = task.signals
        sig.step.connect(self.step)
        sig.progress.connect(self.progress)
        sig.log.connect(self.log)
        sig.finished.connect(lambda result: self._on_finished(result, tool))
        sig.failed.connect(lambda msg, detail, code: self._on_done(
            lambda: self.task_failed.emit(fail_title, msg, detail, code)))
        sig.cancelled.connect(lambda: self._on_done(self.task_cancelled.emit))
        self._current = task
        self.busy_changed.emit(True)
        self._pool.start(task)

    def _on_finished(self, result: object, tool: bool) -> None:
        if tool:
            title, text = result  # type: ignore[misc]
            self._on_done(lambda: self.info.emit(title, text))
        else:
            self._on_done(lambda: self.job_finished.emit(result))

    def _on_done(self, emit) -> None:
        self._current = None
        self.busy_changed.emit(False)
        self.ffmpeg_changed.emit(self.has_ffmpeg())
        emit()


class _PrefixReporter:
    """Thêm "[2/5] " trước mỗi bước khi chạy nhiều file."""

    def __init__(self, inner, prefix: str) -> None:
        self._inner = inner
        self._prefix = prefix

    def step(self, text: str) -> None:
        self._inner.step(self._prefix + text)

    def progress(self, percent: float | None) -> None:
        self._inner.progress(percent)

    def log(self, text: str) -> None:
        self._inner.log(text)
