"""Khuôn chung cho mọi bộ dịch (plugin): Gemini, Google Dịch, OpenAI, Claude."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class BatchRequest:
    """Một lô phụ đề cần dịch, kèm ngữ cảnh."""

    title: str                     # tiêu đề video — chỉ để AI hiểu ngữ cảnh
    source_lang: str               # mã ngôn ngữ nguồn, hoặc "auto"
    target_lang: str               # mã ngôn ngữ đích (languages.TARGET_LANGUAGES)
    lines: tuple[str, ...]         # các dòng cần dịch, đánh số 1..n khi gửi
    context: tuple[tuple[str, str], ...] = ()  # vài dòng trước (gốc, đã dịch) — chỉ để tham khảo
    glossary: tuple[tuple[str, str], ...] = ()  # (gốc, dịch) bắt buộc dùng


@dataclass
class BatchResult:
    lines: list[str]
    names: dict[str, str] = field(default_factory=dict)  # tên riêng AI vừa dịch → dùng cho lô sau


class TranslatorError(Exception):
    """Lỗi của bộ dịch. `message` tiếng Việt cho người dùng, `detail` là lỗi gốc."""

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class QuotaExceeded(TranslatorError):
    """Hết lượt (gói miễn phí) — chuyển sang bộ dịch dự phòng cho phần còn lại."""


class InvalidKey(TranslatorError):
    """Key sai hoặc không có quyền."""


class BadResponse(TranslatorError):
    """AI trả sai định dạng hoặc thiếu/thừa dòng."""


class Translator(Protocol):
    name: str          # tên hiện trên giao diện, ví dụ "Gemini"
    uses_context: bool  # True nếu hiểu được ngữ cảnh/thuật ngữ (AI); Google Dịch = False

    def translate_batch(self, request: BatchRequest) -> BatchResult: ...
