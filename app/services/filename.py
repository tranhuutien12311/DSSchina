"""Làm sạch tên file theo luật Windows."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Iterable

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_HASHTAG = re.compile(r"#\S+")
_SPACES = re.compile(r"\s+")
_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
DEFAULT_MAX_LENGTH = 80


def sanitize_filename(title: str, max_length: int = DEFAULT_MAX_LENGTH, fallback: str = "video") -> str:
    """Biến tiêu đề video thành tên file hợp lệ (không gồm phần mở rộng).

    Bỏ hashtag (tiêu đề Douyin/TikTok thường rất dài vì hashtag), ký tự cấm,
    dấu chấm/khoảng trắng ở cuối, tên dành riêng như CON, và cắt độ dài.
    """
    text = unicodedata.normalize("NFC", title or "")
    without_tags = _HASHTAG.sub(" ", text)
    # Nếu tiêu đề chỉ toàn hashtag thì giữ hashtag (bỏ dấu #) còn hơn mất hết
    if not without_tags.strip():
        without_tags = text.replace("#", " ")
    cleaned = _INVALID_CHARS.sub(" ", without_tags)
    cleaned = _SPACES.sub(" ", cleaned).strip()
    cleaned = cleaned[:max_length].rstrip(" .")
    if not cleaned:
        return fallback
    if cleaned.split(".")[0].upper() in _RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned


def unique_base(directory: Path, base: str, suffixes: Iterable[str]) -> str:
    """Trả về tên gốc chưa đụng file nào: "a" → "a (2)" → "a (3)"…

    `suffixes` là các đuôi sẽ ghi ra, ví dụ [".mp4", ".zh.srt"].
    """
    suffixes = list(suffixes)
    candidate = base
    n = 2
    while any((directory / f"{candidate}{s}").exists() for s in suffixes):
        candidate = f"{base} ({n})"
        n += 1
    return candidate
