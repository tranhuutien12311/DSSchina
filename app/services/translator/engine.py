"""Dịch cả file phụ đề theo ngữ cảnh: chia lô gối đầu, giữ thuật ngữ, tự chuyển bộ dịch dự phòng."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from app.services.common import CancelToken, ProgressFn, StatusFn, no_progress, no_status
from app.services.srt_writer import Segment
from app.services.translator import languages
from app.services.translator.cast import Cast
from app.services.translator.base import (
    BadResponse, BatchRequest, InvalidKey, QuotaExceeded, Translator, TranslatorError,
)

BATCH_SIZE = 40
CONTEXT_LINES = 5  # số dòng cuối lô trước gửi kèm để giữ mạch
# Tốc độ đọc thoải mái (ký tự/giây) để tính độ dài tối đa của câu dịch
CPS_LATIN = 17
CPS_CJK = 9
MIN_BUDGET = 8


def char_budget(seconds: float, target_lang: str) -> int:
    """Câu dịch nên dài tối đa bao nhiêu ký tự để kịp đọc trong `seconds` giây."""
    lang = languages.get(target_lang)
    cps = CPS_CJK if lang and lang.cjk else CPS_LATIN
    return max(MIN_BUDGET, int(seconds * cps))


@dataclass
class TranslationOutcome:
    segments: list[Segment]
    used: set[str] = field(default_factory=set)   # tên các bộ dịch đã thực sự dùng
    notes: list[str] = field(default_factory=list)


def parse_glossary(text: str) -> list[tuple[str, str]]:
    """Mỗi dòng "gốc = dịch". Bỏ qua dòng trống, dòng chú thích (#) và dòng sai."""
    pairs = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        src, _, dst = line.partition("=")
        if src.strip() and dst.strip():
            pairs.append((src.strip(), dst.strip()))
    return pairs


class TranslationEngine:
    """Một engine cho một tác vụ: nếu AI hết lượt thì cả các ngôn ngữ sau cũng dùng dự phòng."""

    def __init__(self, primary: Translator | None, fallback: Translator, glossary: Sequence[tuple[str, str]] = (),
                 batch_size: int = BATCH_SIZE, context_lines: int = CONTEXT_LINES) -> None:
        self._primary = primary
        self._fallback = fallback
        self._glossary = list(glossary)
        self._batch_size = batch_size
        self._context_lines = context_lines

    @property
    def primary_name(self) -> str:
        return self._primary.name if self._primary else self._fallback.name

    @property
    def can_analyze_cast(self) -> bool:
        return callable(getattr(self._primary, "analyze_cast", None))

    def analyze_cast(self, title: str, segments: Sequence[Segment], audio: bytes | None = None,
                     on_status: StatusFn = no_status) -> Cast | None:
        """Phân tích nhân vật bằng bộ dịch AI. Lỗi thì trả None — vẫn dịch được, chỉ kém chuẩn xưng hô."""
        if not self.can_analyze_cast:
            return None
        try:
            return self._primary.analyze_cast(title, segments, audio)  # type: ignore[union-attr]
        except (QuotaExceeded, InvalidKey) as exc:
            on_status(f"Không phân tích được nhân vật: {exc}")
            if isinstance(exc, InvalidKey):
                self._primary = None
            return None
        except TranslatorError as exc:
            on_status(f"Không phân tích được nhân vật: {exc} Vẫn dịch theo ngữ cảnh, không có thông tin ai nói.")
            return None

    def translate(self, segments: Sequence[Segment], title: str, source_lang: str, target_lang: str,
                  on_progress: ProgressFn = no_progress, on_status: StatusFn = no_status,
                  cancel: CancelToken | None = None, cast: Cast | None = None) -> TranslationOutcome:
        """`cast`: kết quả phân tích nhân vật — mỗi dòng gửi kèm [người nói→người nghe]."""
        cancel = cancel or CancelToken()
        outcome = TranslationOutcome(segments=[])
        texts = [s.text for s in segments]
        budgets = [char_budget(s.end - s.start, target_lang) for s in segments]
        use_cast = cast is not None and len(cast.lines) == len(segments)
        tags = cast.line_tags() if use_cast else []
        cast_notes = cast.prompt_notes() if use_cast else ""
        address: dict[tuple[str, str], tuple[str, str]] = {}  # chốt riêng cho từng ngôn ngữ đích
        translated: list[str] = []
        learned: dict[str, str] = {}  # tên riêng AI đã dịch ở các lô trước
        total = max(1, -(-len(texts) // self._batch_size))

        for index, start in enumerate(range(0, len(texts), self._batch_size)):
            cancel.check()
            batch = texts[start:start + self._batch_size]
            ctx_from = max(0, start - self._context_lines)
            glossary = self._glossary + [(k, v) for k, v in learned.items()
                                         if all(k != g for g, _ in self._glossary)]
            request = BatchRequest(
                title=title, source_lang=source_lang, target_lang=target_lang, lines=tuple(batch),
                context=tuple(zip(texts[ctx_from:start], translated[ctx_from:start])),
                glossary=tuple(glossary),
                max_chars=tuple(budgets[start:start + self._batch_size]),
                speakers=tuple(tags[start:start + self._batch_size]),
                cast_notes=cast_notes,
                address=tuple((s, l, c, m) for (s, l), (c, m) in address.items()),
            )
            where = f"dòng {start + 1}–{start + len(batch)}"
            result_lines, names, used_address = self._translate_one(request, outcome, on_status, where)
            translated.extend(result_lines)
            learned.update(names)
            for pair, words in used_address.items():
                address.setdefault(pair, words)  # cách gọi dùng lần đầu được giữ cho cả phim
            on_progress((index + 1) * 100 / total)

        outcome.segments = [Segment(s.start, s.end, t or s.text) for s, t in zip(segments, translated)]
        return outcome

    def _translate_one(self, request: BatchRequest, outcome: TranslationOutcome,
                       on_status: StatusFn, where: str
                       ) -> tuple[list[str], dict[str, str], dict[tuple[str, str], tuple[str, str]]]:
        """`where`: "dòng 41–80" — để báo rõ đoạn nào phải dịch bằng bộ dự phòng."""
        if self._primary is not None:
            for attempt in range(2):
                try:
                    result = self._primary.translate_batch(request)
                    outcome.used.add(self._primary.name)
                    return result.lines, result.names, result.address
                except BadResponse as exc:
                    if attempt == 0:
                        on_status(f"{self._primary.name} trả sai số dòng — thử lại…")
                        continue
                    self._note(outcome, on_status, f"{self._primary.name} trả sai định dạng 2 lần; "
                                                   f"{where} dịch bằng {self._fallback.name}. ({exc})")
                except (QuotaExceeded, InvalidKey) as exc:
                    first = where.split("–")[0]
                    self._note(outcome, on_status, f"{exc} Từ {first} trở đi (và các ngôn ngữ sau) dịch bằng "
                                                   f"{self._fallback.name} — không hiểu ngữ cảnh bằng AI.")
                    self._primary = None  # tắt luôn cho các lô/ngôn ngữ sau
                except TranslatorError as exc:
                    self._note(outcome, on_status, f"{exc} {where.capitalize()} dịch bằng {self._fallback.name}.")
                break
        result = self._fallback.translate_batch(request)
        outcome.used.add(self._fallback.name)
        return result.lines, {}, {}

    @staticmethod
    def _note(outcome: TranslationOutcome, on_status: StatusFn, text: str) -> None:
        on_status(text)
        if text not in outcome.notes:
            outcome.notes.append(text)


__all__ = ["TranslationEngine", "TranslationOutcome", "parse_glossary", "languages"]
