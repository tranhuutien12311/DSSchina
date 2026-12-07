"""Phân tích NHÂN VẬT trước khi dịch: ai nói câu nào, nói với ai, quan hệ giữa họ.

Một lượt AI cho cả video (có thể kèm âm thanh để phân biệt giọng). Kết quả dùng cho mọi
ngôn ngữ đích và được lưu ra `ten-video.nhan-vat.json` cạnh file phụ đề để dùng lại.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Sequence

from app.services.srt_writer import Segment
from app.services.translator.base import BadResponse

CAST_SUFFIX = ".nhan-vat.json"
UNKNOWN = "?"


@dataclass(frozen=True)
class Character:
    id: str            # "C1", "C2"… — dùng trong câu lệnh dịch
    name: str          # tên/cách gọi trong lời thoại gốc, ví dụ 彪姐
    name_vi: str       # tên hiển thị tiếng Việt (Hán Việt), ví dụ "Chị Bưu"
    gender: str        # "female" | "male" | "unknown"
    role: str          # vai / tuổi / vai vế, tiếng Anh ngắn gọn: "stray cat gang boss, adult"


@dataclass(frozen=True)
class Relation:
    a: str             # id nhân vật
    b: str
    description: str   # "C2 is C1's loyal underling; speaks respectfully to C1"


@dataclass(frozen=True)
class CastLine:
    start: float
    end: float
    text: str
    speaker: str = UNKNOWN   # id hoặc "?"
    listener: str = UNKNOWN  # id, "ALL" (nói với nhiều người) hoặc "?"


@dataclass
class Cast:
    characters: list[Character] = field(default_factory=list)
    relations: list[Relation] = field(default_factory=list)
    lines: list[CastLine] = field(default_factory=list)
    used_audio: bool = False

    # ---------- tiện ích ----------
    def by_id(self) -> dict[str, Character]:
        return {c.id: c for c in self.characters}

    def label(self, who: str) -> str:
        """Tên tiếng Việt cho giao diện."""
        if who == "ALL":
            return "mọi người"
        char = self.by_id().get(who)
        return char.name_vi or char.name if char else ""

    def line_tags(self) -> list[str]:
        """Nhãn gửi kèm từng dòng khi dịch: "C2→C1", "C1→ALL", "" nếu không rõ."""
        known = self.by_id()
        tags = []
        for line in self.lines:
            if line.speaker not in known:
                tags.append("")
            elif line.listener in known or line.listener == "ALL":
                tags.append(f"{line.speaker}→{line.listener}")
            else:
                tags.append(line.speaker)
        return tags

    def prompt_notes(self) -> str:
        """Mô tả nhân vật + quan hệ để đưa vào câu lệnh dịch."""
        if not self.characters:
            return ""
        out = ["Characters (ids used in the [speaker→listener] tags):"]
        for c in self.characters:
            out.append(f"- {c.id}: {c.name} ({c.gender}; {c.role})")
        if self.relations:
            out.append("Relationships:")
            out.extend(f"- {r.a} & {r.b}: {r.description}" for r in self.relations)
        return "\n".join(out)

    def matches(self, segments: Sequence[Segment]) -> bool:
        """File phân tích cũ có đúng với bộ phụ đề này không (để dùng lại)."""
        return (len(self.lines) == len(segments)
                and all(abs(l.start - s.start) < 0.05 and l.text == s.text for l, s in zip(self.lines, segments)))

    # ---------- lưu / đọc ----------
    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2)

    @classmethod
    def from_json(cls, text: str) -> "Cast":
        data = json.loads(text)
        return cls(
            characters=[Character(**c) for c in data.get("characters", [])],
            relations=[Relation(**r) for r in data.get("relations", [])],
            lines=[CastLine(**l) for l in data.get("lines", [])],
            used_audio=bool(data.get("used_audio", False)),
        )


def cast_path_for(subtitle: Path) -> Path:
    """"Phim.zh.srt" → "Phim.nhan-vat.json" (cùng thư mục)."""
    stem = subtitle.name
    for suffix in (".srt",):
        stem = stem.removesuffix(suffix)
    base, dot, lang = stem.rpartition(".")
    if dot and base and 2 <= len(lang) <= 6:
        stem = base
    return subtitle.with_name(stem + CAST_SUFFIX)


def load_cast(path: Path) -> Cast | None:
    try:
        return Cast.from_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError, KeyError):
        return None


# ======================= câu lệnh phân tích =======================
CAST_SYSTEM_PROMPT = (
    "You analyse the cast of a short video (Douyin / TikTok drama, often with talking animals) so that "
    "its subtitles can be translated with the right pronouns and forms of address. Use the audio (voices, "
    "who answers whom) when it is provided, plus the dialogue itself. Be consistent: one id per character."
)

CAST_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "characters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"}, "name": {"type": "string"}, "name_vi": {"type": "string"},
                    "gender": {"type": "string", "enum": ["female", "male", "unknown"]},
                    "role": {"type": "string"},
                },
                "required": ["id", "name", "name_vi", "gender", "role"],
                "additionalProperties": False,
            },
        },
        "relations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"a": {"type": "string"}, "b": {"type": "string"},
                               "description": {"type": "string"}},
                "required": ["a", "b", "description"],
                "additionalProperties": False,
            },
        },
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "speaker": {"type": "string"},
                               "listener": {"type": "string"}},
                "required": ["id", "speaker", "listener"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["characters", "relations", "lines"],
    "additionalProperties": False,
}


def _ts(seconds: float) -> str:
    m, s = divmod(seconds, 60)
    return f"{int(m):02d}:{s:05.2f}"


def build_cast_prompt(title: str, segments: Sequence[Segment], with_audio: bool) -> str:
    parts = []
    if title.strip():
        parts.append(f"Video title: {title.strip()}")
    parts.append(
        "Identify every speaking character and, for EACH numbered subtitle line, who speaks it and to whom.\n"
        "- characters: id C1, C2…; name = how they are called in the dialogue (original language), or a short "
        "description if never named; name_vi = Vietnamese display name (Sino-Vietnamese reading for Chinese "
        "names, e.g. 彪姐 → Chị Bưu); gender; role = species/age/social position in a few English words.\n"
        "- relations: one item per pair that talks to each other, describing hierarchy, closeness and tone "
        "(e.g. 'C2 is C1's underling and addresses her respectfully as big sister').\n"
        f"- lines: exactly {len(segments)} items, ids 1..{len(segments)}; speaker = character id or \"?\" if "
        "unclear; listener = character id, \"ALL\" for a group, or \"?\".\n"
        + ("Listen to the attached audio to tell the voices apart; the timestamps match the audio."
           if with_audio else "No audio is available: infer speakers from the dialogue only.")
    )
    parts.append("Subtitles:\n" + "\n".join(
        f"{i}. [{_ts(s.start)}–{_ts(s.end)}] {s.text}" for i, s in enumerate(segments, start=1)))
    return "\n\n".join(parts)


def parse_cast(text: str, segments: Sequence[Segment], used_audio: bool) -> Cast:
    try:
        data = json.loads(text.strip().removeprefix("```json").removeprefix("```").removesuffix("```"))
    except ValueError as exc:
        raise BadResponse("Phân tích nhân vật không trả JSON.", text[:300]) from exc
    if not isinstance(data, dict):
        raise BadResponse("Phân tích nhân vật trả sai định dạng.", text[:300])
    characters = []
    for c in data.get("characters") or []:
        try:
            characters.append(Character(str(c["id"]).strip(), str(c.get("name", "")).strip(),
                                        str(c.get("name_vi", "")).strip(), str(c.get("gender", "unknown")),
                                        str(c.get("role", "")).strip()))
        except (KeyError, TypeError):
            continue
    ids = {c.id for c in characters}
    relations = [Relation(str(r["a"]), str(r["b"]), str(r.get("description", "")))
                 for r in data.get("relations") or []
                 if isinstance(r, dict) and r.get("a") in ids and r.get("b") in ids]
    by_line: dict[int, tuple[str, str]] = {}
    for item in data.get("lines") or []:
        try:
            spk, lst = str(item["speaker"]).strip(), str(item["listener"]).strip()
            by_line[int(item["id"])] = (spk if spk in ids else UNKNOWN,
                                        lst if lst in ids or lst == "ALL" else UNKNOWN)
        except (KeyError, TypeError, ValueError):
            continue
    if not characters or not by_line:
        raise BadResponse("Phân tích nhân vật không có nhân vật / dòng nào.", text[:300])
    lines = [CastLine(s.start, s.end, s.text, *by_line.get(i, (UNKNOWN, UNKNOWN)))
             for i, s in enumerate(segments, start=1)]
    return Cast(characters, relations, lines, used_audio)
