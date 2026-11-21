"""Điều phối các bước của một tác vụ: tải → MP3 → phụ đề → đưa file ra thư mục kết quả.

Không phụ thuộc Qt để dễ test. Mọi file được tạo trong một thư mục tạm cạnh thư
mục kết quả, chỉ chuyển ra ngoài khi tất cả các bước thành công — huỷ giữa chừng
hay gặp lỗi đều không để lại file dở dang.
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.job import JobOptions, JobResult
from app.services.audio import AudioService
from app.services.common import CancelToken, UserError
from app.services.downloader import QUALITY_LABELS, Downloader, DownloadRequest
from app.services.ffmpeg import FfmpegManager
from app.services.filename import sanitize_filename, unique_base
from app.services.platform import Platform
from app.services.srt_writer import write_srt
from app.services.transcriber import Transcriber


class Reporter(Protocol):
    def step(self, text: str) -> None: ...
    def progress(self, percent: float | None) -> None: ...
    def log(self, text: str) -> None: ...


@dataclass
class Services:
    ffmpeg: FfmpegManager
    downloader: Downloader
    audio: AudioService
    transcriber: Transcriber


def run_job(options: JobOptions, services: Services, reporter: Reporter, cancel: CancelToken) -> JobResult:
    problem = options.validate()
    if problem:
        raise UserError(problem)
    services.ffmpeg.require()
    output_dir = options.output_dir
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise UserError(f"Không tạo được thư mục lưu: {output_dir}\nChi tiết: {exc}") from exc

    work = Path(tempfile.mkdtemp(prefix=".dsschina-", dir=output_dir))
    try:
        return _run(options, services, reporter, cancel, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _run(options: JobOptions, services: Services, reporter: Reporter, cancel: CancelToken,
         work: Path) -> JobResult:
    result = JobResult(output_dir=options.output_dir)
    staged: list[tuple[Path, str]] = []  # (file trong thư mục tạm, đuôi file đích)

    # 1. Tải video
    reporter.step(f"Đang tải video {options.platform.value} ({QUALITY_LABELS[options.quality]})")
    download = services.downloader.download(
        DownloadRequest(options.url, options.platform, work, options.quality, options.cookies),
        on_progress=reporter.progress, on_status=reporter.log, cancel=cancel,
    )
    reporter.log(f"Đã tải: “{download.title[:100]}” — {download.resolution_label}")
    if options.want_mp4:
        staged.append((download.path, ".mp4"))

    # 2. MP3
    if options.want_mp3:
        cancel.check()
        reporter.step("Đang tạo MP3")
        mp3 = services.audio.to_mp3(download.path, work / "audio.mp3", options.mp3_bitrate_kbps,
                                    on_progress=reporter.progress, cancel=cancel)
        staged.append((mp3, ".mp3"))

    # 3. Phụ đề từ giọng nói
    if options.want_srt:
        cancel.check()
        if not services.audio.has_audio(download.path):
            result.notes.append("Video không có tiếng nên không tạo được phụ đề giọng nói.")
        else:
            reporter.step("Đang tách âm thanh cho nhận dạng giọng nói")
            wav = services.audio.extract_wav16k(download.path, work / "speech.wav",
                                                on_progress=reporter.progress, cancel=cancel)
            reporter.step("Đang nhận dạng giọng nói (Whisper)")
            # Douyin gần như luôn là tiếng Trung → chỉ định sẵn cho nhanh và chính xác hơn
            hint = "zh" if options.platform is Platform.DOUYIN else None
            transcript = services.transcriber.transcribe(
                wav, language=hint, on_progress=reporter.progress, on_status=reporter.log, cancel=cancel,
            )
            if transcript.segments:
                srt = write_srt(transcript.segments, work / "subtitle.srt")
                staged.append((srt, f".{transcript.language}.srt"))
                reporter.log(f"Nhận dạng được {len(transcript.segments)} dòng phụ đề "
                             f"(ngôn ngữ: {transcript.language}).")
            else:
                result.notes.append("Không nghe thấy lời thoại nào trong video "
                                    "(chế độ chữ trên hình sẽ có ở phần sau).")

    # 4. Đưa file ra thư mục kết quả với tên sạch, không đè file cũ
    cancel.check()
    reporter.step("Đang lưu file")
    reporter.progress(None)
    base = unique_base(options.output_dir, sanitize_filename(download.title), [s for _, s in staged])
    for src, suffix in staged:
        dst = options.output_dir / f"{base}{suffix}"
        shutil.move(str(src), dst)
        result.files.append(dst)
    reporter.progress(100.0)
    return result
