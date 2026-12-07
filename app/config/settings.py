"""Cài đặt người dùng, lưu ở %APPDATA%\\DSSchina\\settings.json."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from app import paths
from app.services.translator.languages import DEFAULT_TARGETS, is_target

log = logging.getLogger(__name__)

THEMES = ("light", "dark")
COOKIE_SOURCES = ("edge", "file", "none")
QUALITIES = ("best", "1080", "720", "540")
TRANSLATORS = ("gemini", "openai", "claude", "google")
WHISPER_MODELS = ("large-v3", "large-v3-turbo")


@dataclass
class Settings:
    output_dir: str = ""
    theme: str = "light"
    # Cookie cho Douyin: đọc từ Edge, từ file cookies.txt, hoặc không dùng
    cookie_source: str = "edge"
    cookies_file: str = ""
    # Lựa chọn lần trước trên màn hình chính
    quality: str = "best"
    want_mp4: bool = True
    want_mp3: bool = False
    want_srt: bool = False
    mp3_bitrate_kbps: int = 192
    last_media_dir: str = ""  # thư mục lần trước chọn file video trên máy
    # Phụ đề từ giọng nói
    whisper_model: str = "large-v3"
    zh_subtitle_style: bool = True
    cast_audio: bool = True  # gửi âm thanh cho Gemini để nhận ra nhân vật
    # Dịch phụ đề. API key chỉ nằm trong file này (ngoài mã nguồn), repr=False để không lọt vào log
    translate_to: list[str] = field(default_factory=lambda: list(DEFAULT_TARGETS))
    translator: str = "gemini"
    gemini_key: str = field(default="", repr=False)
    gemini_model: str = ""
    openai_key: str = field(default="", repr=False)
    openai_model: str = ""
    claude_key: str = field(default="", repr=False)
    claude_model: str = ""
    glossary: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.translate_to, list):
            self.translate_to = list(DEFAULT_TARGETS)
        self.translate_to = [c for c in self.translate_to if is_target(c)]
        if self.translator not in TRANSLATORS:
            self.translator = "gemini"
        if not self.output_dir:
            self.output_dir = str(paths.default_output_dir())
        if self.theme not in THEMES:
            self.theme = "light"
        if self.cookie_source not in COOKIE_SOURCES:
            self.cookie_source = "edge"
        if self.quality not in QUALITIES:
            self.quality = "best"
        if self.whisper_model not in WHISPER_MODELS:
            self.whisper_model = "large-v3"

    def api_key(self, provider: str) -> str:
        return getattr(self, f"{provider}_key", "") if provider in ("gemini", "openai", "claude") else ""

    def model(self, provider: str) -> str:
        return getattr(self, f"{provider}_model", "") if provider in ("gemini", "openai", "claude") else ""


class SettingsStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (paths.config_dir() / "settings.json")

    def load(self) -> Settings:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return Settings()
        except (OSError, ValueError) as exc:
            log.warning("Không đọc được %s (%s) — dùng cài đặt mặc định", self.path, exc)
            return Settings()
        known = {f.name for f in fields(Settings)}
        # Bỏ qua khoá lạ (từ phiên bản khác) thay vì báo lỗi
        return Settings(**{k: v for k, v in raw.items() if k in known})

    def save(self, settings: Settings) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)
