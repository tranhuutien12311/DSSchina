"""Chuẩn hoá phụ đề cho RÕ RÀNG: chia dòng, dấu câu, thời lượng, khoảng cách — và tự kiểm tra lỗi.

Không phụ thuộc Whisper hay Qt; dùng chung cho mọi nguồn phụ đề (giọng nói, sau này OCR).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from app.services.srt_writer import Segment

# ---- Giới hạn cho một dòng phụ đề (theo chuẩn phụ đề phổ biến) ----
MAX_LINE_SECONDS = 6.0
MAX_LINE_CHARS = 42      # chữ Latin
MAX_LINE_CJK = 18        # chữ Trung/Nhật/Hàn
MIN_LINE_SECONDS = 1.0   # ngắn hơn thì không kịp đọc
MIN_GAP_SECONDS = 0.08   # khoảng nghỉ giữa hai dòng để mắt nhận ra dòng mới
PAUSE_BREAK_SECONDS = 0.6  # người nói ngừng lâu hơn mức này → sang dòng mới
CPS_CJK = 9.0            # tốc độ đọc thoải mái: chữ/giây
CPS_LATIN = 20.0

_SENTENCE_END = tuple(".!?。！？…")
_BREAK_AFTER = _SENTENCE_END + tuple(",;:，；：、")


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str  # faster-whisper để sẵn dấu cách đầu từ cho tiếng Anh; tiếng Trung thì không


def is_cjk(text: str) -> bool:
    return any("぀" <= ch <= "鿿" or "가" <= ch <= "힯" for ch in text)


def visible_len(text: str) -> int:
    return len(text.replace(" ", ""))


def _join(words: Sequence[Word]) -> str:
    return "".join(w.text for w in words).strip()


# ======================= chia dòng =======================
def split_long_segment(seg: Segment, words: list[Word]) -> list[Segment]:
    """Tách một đoạn nhận dạng thành các dòng dễ đọc, theo mốc thời gian từng chữ.

    Sang dòng mới khi: dòng quá dài / quá lâu, người nói ngừng, hoặc hết câu.
    Khi phải ngắt vì quá dài, lùi về dấu câu gần nhất để không cắt ngang ý.
    """
    text = seg.text.strip()
    limit = MAX_LINE_CJK if is_cjk(text) else MAX_LINE_CHARS
    has_pause = any(b.start - a.end > PAUSE_BREAK_SECONDS for a, b in zip(words, words[1:]))
    if not words or (seg.end - seg.start <= MAX_LINE_SECONDS and len(text) <= limit and not has_pause):
        return [Segment(seg.start, seg.end, text)] if text else []

    lines: list[Segment] = []
    current: list[Word] = []

    def flush(upto: int | None = None) -> None:
        taken = current[:upto] if upto is not None else current[:]
        line = _join(taken)
        if line:
            lines.append(Segment(taken[0].start, taken[-1].end, line))
        del current[:len(taken)]

    for word in words:
        if current:
            paused = word.start - current[-1].end > PAUSE_BREAK_SECONDS
            candidate = _join(current + [word])
            too_long = len(candidate) > limit or word.end - current[0].start > MAX_LINE_SECONDS
            if paused:
                flush()
            elif too_long:
                flush(_best_break(current))
        current.append(word)
        if word.text.strip().endswith(_SENTENCE_END) and len(_join(current)) >= limit // 2:
            flush()
    if current:
        flush()
    return lines


def _best_break(current: list[Word]) -> int:
    """Vị trí ngắt đẹp nhất: sau dấu câu cuối cùng nằm ở nửa sau dòng; không có thì ngắt hết."""
    for i in range(len(current) - 1, len(current) // 3, -1):
        if current[i].text.strip().endswith(_BREAK_AFTER):
            return i + 1
    return len(current)


# ======================= dấu câu =======================
_ZH_SOFT_PUNCT = re.compile(r"[，。、；：,.;:]+")
_SPACES = re.compile(r"\s+")


def zh_subtitle_style(text: str) -> str:
    """Kiểu phụ đề Trung: dấu phẩy/chấm/chấm phẩy → khoảng trắng; giữ ？！… và ngoặc kép.

    "你好，我是小明。" → "你好 我是小明"
    """
    text = _ZH_SOFT_PUNCT.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


# ======================= thời lượng =======================
def reading_seconds(text: str) -> float:
    cps = CPS_CJK if is_cjk(text) else CPS_LATIN
    return visible_len(text) / cps


def merge_adjacent_duplicates(segments: Sequence[Segment], max_gap: float = 0.5) -> list[Segment]:
    """Hai dòng liền nhau y hệt nhau (Whisper đôi khi lặp ở chỗ ngắt đoạn) → gộp làm một."""
    result: list[Segment] = []
    for seg in segments:
        if result and seg.text == result[-1].text and seg.start - result[-1].end <= max_gap:
            prev = result[-1]
            result[-1] = Segment(prev.start, max(prev.end, seg.end), prev.text)
        else:
            result.append(seg)
    return result


MERGE_IF_SHOWN_UNDER = 0.5  # dòng chỉ hiện được dưới mức này trước khi dòng sau tới → gộp vào dòng sau


def merge_too_short(segments: Sequence[Segment]) -> list[Segment]:
    """Câu cảm thán cực ngắn sát ngay câu sau ("耶" 0,18 giây rồi "你大爷") → gộp thành một dòng,
    miễn dòng gộp không quá dài/quá lâu. Không gộp thì dòng đó nháy qua, không đọc kịp."""
    ordered = sorted(segments, key=lambda s: s.start)
    result: list[Segment] = []
    i = 0
    while i < len(ordered):
        seg = ordered[i]
        if i + 1 < len(ordered):
            nxt = ordered[i + 1]
            joined = f"{seg.text} {nxt.text}"
            limit = MAX_LINE_CJK if is_cjk(joined) else MAX_LINE_CHARS
            if (nxt.start - seg.start < MERGE_IF_SHOWN_UNDER and len(joined) <= limit
                    and nxt.end - seg.start <= MAX_LINE_SECONDS):
                ordered[i + 1] = Segment(seg.start, max(seg.end, nxt.end), joined)
                i += 1
                continue
        result.append(seg)
        i += 1
    return result


def fix_timing(segments: Sequence[Segment]) -> list[Segment]:
    """Đủ thời gian để đọc, không chồng lên nhau, có khoảng nghỉ nhỏ giữa hai dòng.

    Dòng ngắn được kéo dài vào khoảng lặng phía sau (không bao giờ đè dòng kế tiếp);
    mốc bắt đầu giữ nguyên vì đó là lúc người nói cất tiếng.
    """
    ordered = sorted((s for s in segments if s.text.strip()), key=lambda s: s.start)
    result: list[Segment] = []
    for i, seg in enumerate(ordered):
        next_start = ordered[i + 1].start if i + 1 < len(ordered) else float("inf")
        wanted = max(MIN_LINE_SECONDS, reading_seconds(seg.text))
        end = max(seg.end, seg.start + wanted)
        limit = next_start - MIN_GAP_SECONDS
        if end > limit:
            # Nhường dòng sau, nhưng không cắt ngắn hơn thời gian thật người nói
            end = max(min(end, limit), min(seg.end, limit))
        end = max(end, min(seg.start + 0.2, limit))  # hiện ít nhất 0,2 giây nếu không đè dòng sau
        result.append(Segment(seg.start, end, seg.text))
    return result


def finalize(segments: Sequence[Segment], language: str, zh_style: bool = True) -> list[Segment]:
    """Bước cuối trước khi ghi .srt."""
    cleaned = []
    for seg in segments:
        text = seg.text.strip()
        if zh_style and language == "zh":
            text = zh_subtitle_style(text)
        if text:
            cleaned.append(Segment(seg.start, seg.end, text))
    return fix_timing(merge_too_short(merge_adjacent_duplicates(cleaned)))


# ======================= tự kiểm tra =======================
def check_quality(segments: Sequence[Segment]) -> list[str]:
    """Liệt kê dòng có vấn đề (số dòng tính từ 1, như trong file .srt)."""
    warnings: list[str] = []
    for i, seg in enumerate(segments, start=1):
        text = seg.text.strip()
        duration = seg.end - seg.start
        limit = MAX_LINE_CJK if is_cjk(text) else MAX_LINE_CHARS
        if not text:
            warnings.append(f"Dòng {i}: trống.")
            continue
        if duration <= 0:
            warnings.append(f"Dòng {i}: thời gian kết thúc không sau thời gian bắt đầu.")
            continue
        if i < len(segments) and seg.end > segments[i].start + 1e-6:
            warnings.append(f"Dòng {i}: chồng thời gian với dòng {i + 1}.")
        if len(text) > limit * 1.5:
            warnings.append(f"Dòng {i}: quá dài ({len(text)} ký tự).")
        if visible_len(text) / duration > (CPS_CJK if is_cjk(text) else CPS_LATIN) * 1.6:
            warnings.append(f"Dòng {i}: hiện quá nhanh, khó đọc kịp ({duration:.1f} giây).")
    return warnings
