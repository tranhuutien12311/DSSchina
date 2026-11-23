"""Các ngôn ngữ đích có trong mục "Dịch sang"."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str          # mã dùng trong tên file: tieu-de.vi.srt
    label: str         # hiện trên giao diện
    english_name: str  # dùng trong câu lệnh gửi AI
    google_code: str   # mã của Google Dịch


TARGET_LANGUAGES: tuple[Language, ...] = (
    Language("vi", "Tiếng Việt", "Vietnamese", "vi"),
    Language("en", "English", "English", "en"),
    Language("ja", "日本語", "Japanese", "ja"),
    Language("ko", "한국어", "Korean", "ko"),
    Language("th", "ไทย", "Thai", "th"),
    Language("id", "Indonesia", "Indonesian", "id"),
    Language("zh", "中文 (giản thể)", "Simplified Chinese", "zh-CN"),
)
_BY_CODE = {lang.code: lang for lang in TARGET_LANGUAGES}

# Tên một số ngôn ngữ nguồn hay gặp (mã của Whisper) để ghi vào câu lệnh cho AI
_SOURCE_NAMES = {
    "zh": "Chinese", "en": "English", "ja": "Japanese", "ko": "Korean", "vi": "Vietnamese",
    "th": "Thai", "id": "Indonesian", "yue": "Cantonese", "fr": "French", "es": "Spanish",
    "de": "German", "ru": "Russian", "pt": "Portuguese",
}
DEFAULT_TARGETS = ("vi",)


def get(code: str) -> Language | None:
    return _BY_CODE.get(code)


def is_target(code: str) -> bool:
    return code in _BY_CODE


def source_name(code: str) -> str:
    """Tên tiếng Anh của ngôn ngữ nguồn; "auto"/không rõ → để AI tự nhận."""
    return _SOURCE_NAMES.get(code, "the original language (detect it yourself)")


def google_source_code(code: str) -> str:
    if code == "zh":
        return "zh-CN"
    return code if code in _SOURCE_NAMES else "auto"


def same_language(source: str, target: str) -> bool:
    return source == target or (source in ("zh", "yue") and target == "zh")
