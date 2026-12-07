"""Soạn câu lệnh dịch theo ngữ cảnh và đọc kết quả JSON — dùng chung cho mọi bộ dịch AI."""

from __future__ import annotations

import json
from typing import Any

from app.services.translator import languages
from app.services.translator.base import BadResponse, BatchRequest, BatchResult

SYSTEM_PROMPT = (
    "You are a professional subtitle translator for short videos (Douyin / TikTok). "
    "Translate naturally and concisely, in a spoken style that reads well as on-screen subtitles. "
    "Each numbered input line is one subtitle line: translate it into exactly one output line with the "
    "same id — never merge, split, drop or reorder lines, and never add explanations. "
    "Keep proper names consistent with the glossary and with earlier lines. "
    "Translate exclamations, interjections and onomatopoeia into what a native speaker would naturally "
    "say in that situation, not word for word (e.g. \"Help!\" -> \"Cứu với!\" in Vietnamese, not "
    "\"Giúp đỡ!\"). Chinese money words 块/元 mean yuan, never dollars. "
    "When a line shows a [max N chars] budget, keep the translation within it by choosing shorter natural "
    "wording — never drop meaning to fit."
)

# JSON Schema chuẩn (Claude / OpenAI). Gemini dùng bản chuyển đổi trong gemini.py.
RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "text": {"type": "string"}},
                "required": ["id", "text"],
                "additionalProperties": False,
            },
        },
        "address": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"speaker": {"type": "string"}, "listener": {"type": "string"},
                               "call": {"type": "string"}, "self": {"type": "string"}},
                "required": ["speaker", "listener", "call", "self"],
                "additionalProperties": False,
            },
        },
        "names": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"source": {"type": "string"}, "target": {"type": "string"}},
                "required": ["source", "target"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["translations", "names", "address"],
    "additionalProperties": False,
}

_TARGET_HINTS = {
    "vi": "For Chinese personal names and nicknames, prefer the Sino-Vietnamese (Hán-Việt) reading, "
          "e.g. 小明 → Tiểu Minh. 块/元 → \"tệ\". Choose Vietnamese pronouns (tôi/tao/mày/anh/chị/em/"
          "ông/bà/con/cậu/tớ…) from the relationship, age and tone between the speakers, and keep each "
          "pair's pronouns consistent across all lines.",
    "zh": "Use Simplified Chinese characters.",
    "zh-TW": "Use Traditional Chinese characters and wording natural in Taiwan.",
    "ko": "Use the speech level (반말 / 존댓말) that fits each relationship, consistently.",
    "ja": "Use natural spoken Japanese with a politeness level that fits each relationship, consistently.",
    "th": "Use pronouns and polite particles (ครับ/ค่ะ) that fit each speaker's gender and relationship "
          "when it is clear from context.",
}


def build_user_prompt(req: BatchRequest) -> str:
    target = languages.get(req.target_lang)
    target_name = target.english_name if target else req.target_lang
    parts = [
        f"Translate the subtitle lines from {languages.source_name(req.source_lang)} into {target_name}.",
    ]
    if hint := _TARGET_HINTS.get(req.target_lang):
        parts.append(hint)
    if req.title.strip():
        parts.append(f"Video title (context only, do not translate): {req.title.strip()}")
    if req.cast_notes:
        parts.append(req.cast_notes + "\nEach line below is tagged [speaker→listener] with these ids "
                     "(\"ALL\" = a group, missing tag = unknown). Choose pronouns, forms of address and politeness "
                     "from WHO speaks to WHOM and their relationship.")
    if req.address:
        parts.append("Forms of address already used earlier — keep using exactly these:\n" + "\n".join(
            f"- {spk}→{lst}: calls the listener \"{call}\", refers to self as \"{me}\""
            for spk, lst, call, me in req.address))
    if req.glossary:
        parts.append("Glossary — always use these translations:\n"
                     + "\n".join(f"- {src} → {dst}" for src, dst in req.glossary))
    if req.context:
        parts.append("Previous lines (context only — already translated, do NOT output them):\n"
                     + "\n".join(f"- {src} → {dst}" for src, dst in req.context))
    parts.append(
        f"Return JSON with exactly {len(req.lines)} items in \"translations\" (ids 1..{len(req.lines)}), "
        "and in \"names\" list any proper names (people, pets, places, nicknames) you translated in "
        "these lines, with your translation (empty list if none). In \"address\" list, for each "
        "speaker→listener pair tagged in these lines, the word the speaker uses for the listener (\"call\") "
        "and for themself (\"self\") in your translation (empty list if not applicable).\n\nLines:\n"
        + "\n".join(_numbered(i, line, req) for i, line in enumerate(req.lines, start=1))
    )
    return "\n\n".join(parts)


def _numbered(i: int, line: str, req: BatchRequest) -> str:
    tags = []
    if len(req.speakers) == len(req.lines) and req.speakers[i - 1]:
        tags.append(f"[{req.speakers[i - 1]}]")
    if len(req.max_chars) == len(req.lines):
        tags.append(f"[max {req.max_chars[i - 1]} chars]")
    return " ".join([f"{i}.", *tags, line])


def parse_response(text: str, expected: int) -> BatchResult:
    """Đọc JSON trả về; báo BadResponse nếu thiếu/thừa/lệch số dòng."""
    try:
        data = json.loads(_strip_code_fence(text))
    except ValueError as exc:
        raise BadResponse("Bộ dịch trả về không phải JSON.", text[:300]) from exc
    items = data.get("translations") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise BadResponse("Bộ dịch trả về thiếu danh sách bản dịch.", text[:300])
    by_id: dict[int, str] = {}
    for item in items:
        try:
            by_id[int(item["id"])] = str(item["text"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
    if sorted(by_id) != list(range(1, expected + 1)):
        raise BadResponse(f"Bộ dịch trả {len(by_id)} dòng thay vì {expected}.", text[:300])
    names: dict[str, str] = {}
    for item in data.get("names") or []:
        if isinstance(item, dict) and item.get("source") and item.get("target"):
            names[str(item["source"]).strip()] = str(item["target"]).strip()
    address: dict[tuple[str, str], tuple[str, str]] = {}
    for item in data.get("address") or []:
        if isinstance(item, dict) and item.get("speaker") and item.get("listener") and item.get("call"):
            address[(str(item["speaker"]).strip(), str(item["listener"]).strip())] = (
                str(item["call"]).strip(), str(item.get("self") or "").strip())
    return BatchResult(lines=[by_id[i] for i in range(1, expected + 1)], names=names, address=address)


def _strip_code_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t
        t = t.rsplit("```", 1)[0]
    return t.strip()
