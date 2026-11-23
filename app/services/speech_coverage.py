"""Kiểm tra phụ đề có ĐẦY ĐỦ không: so các đoạn có tiếng người (VAD) với các dòng đã nhận dạng.

Chỗ có tiếng người mà chưa có phụ đề → trả về để nhận dạng lại riêng đoạn đó.
"""

from __future__ import annotations

from typing import Sequence

from app.services.srt_writer import Segment

Interval = tuple[float, float]
SAMPLE_RATE = 16000


def speech_regions(audio) -> list[Interval]:
    """Các đoạn có tiếng người (giây), dùng Silero VAD đi kèm faster-whisper."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    options = VadOptions(threshold=0.5, min_speech_duration_ms=250,
                         min_silence_duration_ms=300, speech_pad_ms=100)
    return [(t["start"] / SAMPLE_RATE, t["end"] / SAMPLE_RATE)
            for t in get_speech_timestamps(audio, options)]


def _subtract(region: Interval, covers: Sequence[Interval]) -> list[Interval]:
    pieces = [region]
    for c_start, c_end in covers:
        nxt = []
        for p_start, p_end in pieces:
            if c_end <= p_start or c_start >= p_end:
                nxt.append((p_start, p_end))
                continue
            if c_start > p_start:
                nxt.append((p_start, c_start))
            if c_end < p_end:
                nxt.append((c_end, p_end))
        pieces = nxt
    return pieces


# Khoảng nghỉ giữa hai dòng phụ đề / đệm của VAD ngắn hơn mức này là bình thường, không phải thiếu chữ
MIN_PIECE_SECONDS = 0.3


def uncovered(regions: Sequence[Interval], segments: Sequence[Segment], min_len: float = 0.6,
              join_gap: float = 1.0) -> list[Interval]:
    """Phần có tiếng người nhưng không dòng phụ đề nào phủ tới; gộp các mẩu gần nhau."""
    covers = sorted((s.start, s.end) for s in segments)
    holes: list[Interval] = []
    for region in regions:
        holes.extend(p for p in _subtract(region, covers) if p[1] - p[0] >= MIN_PIECE_SECONDS)
    holes.sort()
    merged: list[Interval] = []
    for start, end in holes:
        if merged and start - merged[-1][1] <= join_gap:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return [(s, e) for s, e in merged if e - s >= min_len]


def coverage(regions: Sequence[Interval], segments: Sequence[Segment]) -> float | None:
    """Tỉ lệ thời gian có tiếng người đã có phụ đề (0–1). None nếu không có tiếng người."""
    total = sum(e - s for s, e in regions)
    if total <= 0:
        return None
    missing = sum(e - s for s, e in uncovered(regions, segments, min_len=0.0, join_gap=0.0))
    return max(0.0, 1.0 - missing / total)


def insert_rescued(existing: Sequence[Segment], rescued: Sequence[Segment]) -> list[Segment]:
    """Thêm dòng nhận dạng bù vào đúng chỗ; bỏ dòng bù nào đè quá nửa lên dòng đã có."""
    result = list(existing)
    for new in rescued:
        length = max(new.end - new.start, 1e-6)
        overlap = sum(max(0.0, min(new.end, s.end) - max(new.start, s.start)) for s in existing)
        if overlap / length <= 0.5:
            result.append(new)
    return sorted(result, key=lambda s: s.start)
