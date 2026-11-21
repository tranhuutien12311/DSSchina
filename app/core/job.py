"""Mô tả một tác vụ tải và kết quả của nó."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.services.downloader import QUALITY_LABELS, CookieConfig
from app.services.platform import Platform

__all__ = ["JobOptions", "JobResult", "QUALITY_LABELS"]  # UI lấy nhãn chất lượng từ core


@dataclass(frozen=True)
class JobOptions:
    url: str
    platform: Platform
    output_dir: Path
    want_mp4: bool = True
    want_mp3: bool = False
    want_srt: bool = False
    quality: str = "best"
    mp3_bitrate_kbps: int = 192
    cookies: CookieConfig = CookieConfig()

    def validate(self) -> str | None:
        """Trả về lời nhắc tiếng Việt nếu lựa chọn chưa hợp lệ."""
        if not (self.want_mp4 or self.want_mp3 or self.want_srt):
            return "Hãy tick ít nhất một mục: MP4, MP3 hoặc SRT."
        return None


@dataclass
class JobResult:
    output_dir: Path
    files: list[Path] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
