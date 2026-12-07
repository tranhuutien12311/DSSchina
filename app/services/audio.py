"""Chuyển đổi âm thanh bằng ffmpeg: xuất MP3, tách WAV 16 kHz mono cho Whisper."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Sequence

from app.services.common import CancelToken, ProgressFn, UserError, no_progress
from app.services.ffmpeg import FfmpegManager

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class AudioService:
    def __init__(self, ffmpeg: FfmpegManager) -> None:
        self._ffmpeg = ffmpeg

    def duration(self, media: Path) -> float | None:
        cmd = [str(self._ffmpeg.ffprobe()), "-v", "error", "-show_entries", "format=duration",
               "-of", "json", str(media)]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                                 creationflags=_NO_WINDOW, check=True).stdout
            return float(json.loads(out)["format"]["duration"])
        except (subprocess.SubprocessError, OSError, KeyError, ValueError):
            return None

    def has_audio(self, media: Path) -> bool:
        cmd = [str(self._ffmpeg.ffprobe()), "-v", "error", "-select_streams", "a",
               "-show_entries", "stream=index", "-of", "csv=p=0", str(media)]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                                 creationflags=_NO_WINDOW, check=True).stdout
        except (subprocess.SubprocessError, OSError):
            return True  # không chắc thì cứ thử, ffmpeg sẽ báo lỗi rõ hơn
        return bool(out.strip())

    def to_mp3(self, src: Path, dst: Path, bitrate_kbps: int = 192,
               on_progress: ProgressFn = no_progress, cancel: CancelToken | None = None) -> Path:
        self._run(["-i", str(src), "-vn", "-c:a", "libmp3lame", "-b:a", f"{bitrate_kbps}k", str(dst)],
                  src, on_progress, cancel)
        return dst

    def to_speech_mp3(self, src: Path, dst: Path,
                      on_progress: ProgressFn = no_progress, cancel: CancelToken | None = None) -> Path:
        """Âm thanh nhỏ gọn (mono 16 kHz, 32 kbps — ~1 MB / 4 phút) để gửi AI nghe giọng nhân vật."""
        self._run(["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "libmp3lame", "-b:a", "32k",
                   str(dst)], src, on_progress, cancel)
        return dst

    def extract_wav16k(self, src: Path, dst: Path,
                       on_progress: ProgressFn = no_progress, cancel: CancelToken | None = None) -> Path:
        self._run(["-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)],
                  src, on_progress, cancel)
        return dst

    def _run(self, args: Sequence[str], src: Path, on_progress: ProgressFn,
             cancel: CancelToken | None) -> None:
        cancel = cancel or CancelToken()
        total = self.duration(src)
        cmd = [str(self._ffmpeg.ffmpeg()), "-hide_banner", "-loglevel", "error", "-nostats",
               "-y", "-progress", "pipe:1", *args]
        with tempfile.TemporaryFile() as err:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True,
                                    encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
            assert proc.stdout is not None
            try:
                for line in proc.stdout:
                    if cancel.cancelled:
                        proc.kill()
                        cancel.check()
                    key, _, value = line.strip().partition("=")
                    if key == "out_time_us" and total and value.isdigit():
                        on_progress(min(100.0, int(value) / 1e6 * 100 / total))
            finally:
                code = proc.wait()
            if code != 0:
                err.seek(0)
                detail = err.read().decode("utf-8", "replace").strip()[-800:]
                raise UserError(f"ffmpeg lỗi khi xử lý âm thanh.\nChi tiết: {detail or code}")
        on_progress(100.0)
