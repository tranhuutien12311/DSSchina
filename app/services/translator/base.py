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
    max_chars: tuple[int, ...] = ()  # độ dài tối đa nên có của từng dòng (theo thời gian hiện) — rỗng = không giới hạn
    speakers: tuple[str, ...] = ()   # nhãn người nói→người nghe từng dòng, ví dụ "C2→C1" ("" = không rõ)
    cast_notes: str = ""             # mô tả nhân vật + quan hệ (từ bước phân tích nhân vật)
    address: tuple[tuple[str, str, str, str], ...] = ()  # (nói, nghe, gọi người kia, tự xưng) đã chốt


@dataclass
class BatchResult:
    lines: list[str]
    names: dict[str, str] = field(default_factory=dict)  # tên riêng AI vừa dịch → dùng cho lô sau
    # cách xưng hô AI vừa dùng: (nói, nghe) → (gọi người kia, tự xưng) — chốt cho các lô sau
    address: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)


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
