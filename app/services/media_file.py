"""Nhận diện file video/âm thanh có sẵn trên máy (ví dụ tải bằng trình duyệt Cốc Cốc)."""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote

VIDEO_EXTENSIONS = (".mp4", ".mkv", ".webm", ".mov", ".flv", ".avi", ".m4v", ".ts")
AUDIO_EXTENSIONS = (".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus")
SUBTITLE_EXTENSIONS = (".srt",)
MEDIA_EXTENSIONS = VIDEO_EXTENSIONS + AUDIO_EXTENSIONS + SUBTITLE_EXTENSIONS
_LANG_SUFFIX = re.compile(r"^[a-z]{2,3}(-[A-Za-z]{2,4})?$")


def as_local_media(text: str) -> Path | None:
    """Trả về đường dẫn nếu `text` là một file video/âm thanh đang tồn tại."""
    candidate = text.strip().strip('"').strip("'")
    if candidate.lower().startswith("file:///"):  # kéo thả file vào ô nhập sẽ ra dạng file:///C:/...
        candidate = unquote(candidate[len("file:///"):])
    if not candidate or "://" in candidate:
        return None
    path = Path(candidate)
    if path.suffix.lower() not in MEDIA_EXTENSIONS:
        return None
    try:
        return path.resolve() if path.is_file() else None
    except OSError:
        return None


def is_audio_only(path: Path) -> bool:
    return path.suffix.lower() in AUDIO_EXTENSIONS


def is_subtitle(path: Path) -> bool:
    return path.suffix.lower() in SUBTITLE_EXTENSIONS


def subtitle_title_and_lang(path: Path) -> tuple[str, str]:
    """"Phim hay.zh.srt" → ("Phim hay", "zh"); "Phim hay.srt" → ("Phim hay", "auto")."""
    stem = path.stem
    base, dot, suffix = stem.rpartition(".")
    if dot and base and _LANG_SUFFIX.match(suffix):
        return base, suffix.split("-")[0].lower()
    return stem, "auto"


def file_dialog_filter() -> str:
    media = " ".join(f"*{ext}" for ext in VIDEO_EXTENSIONS + AUDIO_EXTENSIONS)
    subs = " ".join(f"*{ext}" for ext in SUBTITLE_EXTENSIONS)
    return f"Video / âm thanh / phụ đề ({media} {subs});;Phụ đề ({subs});;Tất cả (*.*)"
