"""Ghi phụ đề ra file .srt."""

from __future__ import annotations

import re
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


_TIME = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")


def parse_srt(text: str) -> list[Segment]:
    """Đọc nội dung .srt (chịu được số thứ tự sai, dòng trống thừa, dấu . thay ,)."""
    segments: list[Segment] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").replace("﻿", "").strip()):
        lines = block.strip().split("\n")
        for i, line in enumerate(lines):
            m = _TIME.search(line)
            if m:
                h1, m1, s1, f1, h2, m2, s2, f2 = m.groups()
                start = int(h1) * 3600 + int(m1) * 60 + int(s1) + int(f1.ljust(3, "0")[:3]) / 1000
                end = int(h2) * 3600 + int(m2) * 60 + int(s2) + int(f2.ljust(3, "0")[:3]) / 1000
                body = " ".join(l.strip() for l in lines[i + 1:] if l.strip())
                if body:
                    segments.append(Segment(start, end, body))
                break
    return segments


def write_srt(segments: Sequence[Segment], path: Path) -> Path:
    # utf-8-sig để các trình phát cũ trên Windows đọc đúng chữ Trung/Việt
    path.write_text(to_srt(segments), encoding="utf-8-sig")
    return path
