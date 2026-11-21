"""Nhận diện link Douyin / TikTok, kể cả khi dán cả đoạn văn bản chia sẻ."""

from __future__ import annotations

import re
from enum import Enum
from urllib.parse import urlparse


class Platform(Enum):
    DOUYIN = "Douyin"
    TIKTOK = "TikTok"


_URL_RE = re.compile(r"https?://[^\s<>\"'，。！？、]+", re.IGNORECASE)

_HOSTS = {
    Platform.DOUYIN: ("douyin.com", "iesdouyin.com", "douyinvod.com"),
    Platform.TIKTOK: ("tiktok.com",),
}


def extract_url(text: str) -> str | None:
    """Lấy link đầu tiên trong đoạn văn bản (app Douyin chia sẻ kèm chữ)."""
    match = _URL_RE.search(text.strip())
    if match:
        return match.group(0).rstrip(".,;)")
    candidate = text.strip()
    # Cho phép dán thiếu "https://", ví dụ "v.douyin.com/abc/"
    if candidate and " " not in candidate and detect_platform("https://" + candidate):
        return "https://" + candidate
    return None


def detect_platform(url: str) -> Platform | None:
    host = (urlparse(url).hostname or "").lower()
    for platform, domains in _HOSTS.items():
        if any(host == d or host.endswith("." + d) for d in domains):
            return platform
    return None
