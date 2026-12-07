"""Mô tả một tác vụ và kết quả của nó."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.services.downloader import QUALITY_LABELS, CookieConfig
from app.services.media_file import is_subtitle
from app.services.platform import Platform
from app.services.translator import PROVIDERS, TranslationConfig
from app.services.translator.languages import TARGET_LANGUAGES

# UI lấy nhãn chất lượng, danh sách ngôn ngữ và bộ dịch từ core
__all__ = ["JobOptions", "JobResult", "QUALITY_LABELS", "TARGET_LANGUAGES", "PROVIDERS", "TranslationConfig"]


@dataclass(frozen=True)
class JobOptions:
    """Một tác vụ: nguồn là link (url + platform) HOẶC file có sẵn trên máy (video/âm thanh/.srt)."""

    output_dir: Path
    url: str = ""
    platform: Platform | None = None
    local_file: Path | None = None
    want_mp4: bool = True
    want_mp3: bool = False
    want_srt: bool = False
    quality: str = "best"
    mp3_bitrate_kbps: int = 192
    cookies: CookieConfig = CookieConfig()
    translate_to: tuple[str, ...] = ()   # mã ngôn ngữ đích; rỗng = không dịch
    translation: TranslationConfig = TranslationConfig()
    whisper_model: str = "large-v3"
    zh_style: bool = True   # phụ đề tiếng Trung: bỏ dấu phẩy/chấm cuối dòng
    folder_per_video: bool = False  # True: kết quả nằm trong output_dir/<tên video>/
    cast_audio: bool = True  # gửi âm thanh cho AI để nhận ra giọng nhân vật khi dịch

    @property
    def is_local(self) -> bool:
        return self.local_file is not None

    @property
    def is_subtitle_only(self) -> bool:
        return self.local_file is not None and is_subtitle(self.local_file)

    def validate(self) -> str | None:
        """Trả về lời nhắc tiếng Việt nếu lựa chọn chưa hợp lệ."""
        if self.is_subtitle_only:
            if not self.translate_to:
                return "Với file phụ đề .srt, hãy chọn ít nhất một ngôn ngữ ở mục “Dịch sang”."
            return None
        if self.is_local:
            if not (self.want_mp3 or self.want_srt):
                return "Với file có sẵn trên máy, hãy tick MP3 và/hoặc SRT."
            return None
        if self.platform is None or not self.url:
            return "Hãy dán link video Douyin/TikTok hoặc chọn file video trên máy."
        if not (self.want_mp4 or self.want_mp3 or self.want_srt):
            return "Hãy tick ít nhất một mục: MP4, MP3 hoặc SRT."
        return None


@dataclass
class JobResult:
    output_dir: Path
    files: list[Path] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    subtitles: list[Path] = field(default_factory=list)  # các file .srt đã lưu (để xem trước)
