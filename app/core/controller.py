"""Cổng duy nhất giao diện dùng để ra lệnh cho app (UI → core → services)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QThreadPool, Signal

from app import paths
from app.config.settings import Settings, SettingsStore
from app.core.job import JobOptions
from app.core.pipeline import Services, run_job
from app.core.tasks import Task, TaskFn
from app.services import updater
from app.services.audio import AudioService
from app.services.downloader import CookieConfig, YtDlpDownloader
from app.services.ffmpeg import FfmpegManager
from app.services.platform import Platform, detect_platform, extract_url
from app.services.transcriber import WhisperTranscriber


class AppController(QObject):
    busy_changed = Signal(bool)
    step = Signal(str)
    progress = Signal(float)          # 0–100, hoặc -1 = chưa biết tổng
    log = Signal(str)
    job_finished = Signal(object)     # JobResult
    task_failed = Signal(str, str)    # tiêu đề, nội dung
    task_cancelled = Signal()
    info = Signal(str, str)           # tiêu đề, nội dung
    ffmpeg_changed = Signal(bool)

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
        self._current: Task | None = None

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
    def analyze_link(text: str) -> tuple[str | None, Platform | None]:
        url = extract_url(text)
        return url, (detect_platform(url) if url else None)

    # ---------- lệnh ----------
    def start_job(self, text: str) -> str | None:
        """Bắt đầu tải theo lựa chọn trong self.settings. Trả về lời nhắc nếu chưa chạy được."""
        if self.busy:
            return "Đang có tác vụ chạy, hãy chờ xong hoặc bấm Huỷ."
        url, platform = self.analyze_link(text)
        if not url:
            return "Hãy dán link video Douyin hoặc TikTok."
        if platform is None:
            return "Link này không phải Douyin hoặc TikTok."
        s = self.settings
        options = JobOptions(
            url=url, platform=platform, output_dir=Path(s.output_dir),
            want_mp4=s.want_mp4, want_mp3=s.want_mp3, want_srt=s.want_srt,
            quality=s.quality, mp3_bitrate_kbps=s.mp3_bitrate_kbps,
            cookies=CookieConfig(s.cookie_source, s.cookies_file),
        )
        problem = options.validate()
        if problem:
            return problem
        if s.cookie_source == "file" and platform is Platform.DOUYIN and not Path(s.cookies_file).is_file():
            return "Chưa chọn file cookies.txt hợp lệ trong Cài đặt."
        self.save_settings()
        self._submit(lambda rep, cancel: run_job(options, self._services, rep, cancel), "Tải thất bại")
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

    # ---------- nội bộ ----------
    def _submit(self, fn: TaskFn, fail_title: str, tool: bool = False) -> None:
        task = Task(fn)
        sig = task.signals
        sig.step.connect(self.step)
        sig.progress.connect(self.progress)
        sig.log.connect(self.log)
        sig.finished.connect(lambda result: self._on_finished(result, tool))
        sig.failed.connect(lambda msg: self._on_done(lambda: self.task_failed.emit(fail_title, msg)))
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
