"""Ghi phụ đề ra file .srt."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence


@dataclass(frozen=True)
class Segment:
    start: float  # giây
    end: float
    text: str


def format_timestamp(seconds: float) -> str:
    total_ms = max(0, round(seconds * 1000))
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, ms = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def to_srt(segments: Sequence[Segment]) -> str:
    blocks = []
    index = 0
    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue
        index += 1
        end = max(seg.end, seg.start + 0.001)
        blocks.append(f"{index}\n{format_timestamp(seg.start)} --> {format_timestamp(end)}\n{text}\n")
    return "\n".join(blocks)


def write_srt(segments: Sequence[Segment], path: Path) -> Path:
    # utf-8-sig để các trình phát cũ trên Windows đọc đúng chữ Trung/Việt
    path.write_text(to_srt(segments), encoding="utf-8-sig")
    return path
