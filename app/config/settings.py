"""Cài đặt người dùng, lưu ở %APPDATA%\\DSSchina\\settings.json."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from app import paths

log = logging.getLogger(__name__)

THEMES = ("light", "dark")
COOKIE_SOURCES = ("edge", "file", "none")
QUALITIES = ("best", "1080", "720", "540")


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

    def __post_init__(self) -> None:
        if not self.output_dir:
            self.output_dir = str(paths.default_output_dir())
        if self.theme not in THEMES:
            self.theme = "light"
        if self.cookie_source not in COOKIE_SOURCES:
            self.cookie_source = "edge"
        if self.quality not in QUALITIES:
            self.quality = "best"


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
