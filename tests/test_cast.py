"""Phân tích nhân vật + dịch kèm người nói / bảng xưng hô (không gọi mạng)."""

import json
from pathlib import Path

import pytest

from app.services.srt_writer import Segment
from app.services.translator.base import BadResponse, BatchRequest, BatchResult
from app.services.translator.cast import (
    Cast, CastLine, Character, Relation, build_cast_prompt, cast_path_for, load_cast, parse_cast,
)
from app.services.translator.engine import TranslationEngine
from app.services.translator.prompting import build_user_prompt, parse_response

SEGS = [Segment(1.64, 3.04, "有人三千块买你的命"), Segment(7.08, 8.08, "彪姐 是我们啊"), Segment(9.0, 10.0, "大家好")]


def _answer(**over):
    data = {
        "characters": [
            {"id": "C1", "name": "彪姐", "name_vi": "Chị Bưu", "gender": "female", "role": "cat gang boss"},
            {"id": "C2", "name": "牛多", "name_vi": "Ngưu Đa", "gender": "male", "role": "underling cat"},
        ],
        "relations": [{"a": "C2", "b": "C1", "description": "C2 respects C1 as big sister"},
                      {"a": "C9", "b": "C1", "description": "id lạ → bỏ"}],
        "lines": [{"id": 1, "speaker": "C2", "listener": "C1"}, {"id": 2, "speaker": "C2", "listener": "C1"},
                  {"id": 3, "speaker": "C1", "listener": "ALL"}],
    }
    data.update(over)
    return json.dumps(data, ensure_ascii=False)


def test_prompt_lists_numbered_lines_with_times_and_audio_hint():
    p = build_cast_prompt("流浪猫", SEGS, with_audio=True)
    assert "1. [00:01.64–00:03.04] 有人三千块买你的命" in p and "exactly 3 items" in p
    assert "attached audio" in p
    assert "dialogue only" in build_cast_prompt("t", SEGS, with_audio=False)


def test_parse_cast_and_tags():
    cast = parse_cast(_answer(), SEGS, used_audio=True)
    assert [c.name_vi for c in cast.characters] == ["Chị Bưu", "Ngưu Đa"]
    assert len(cast.relations) == 1                       # quan hệ có id lạ bị bỏ
    assert cast.line_tags() == ["C2→C1", "C2→C1", "C1→ALL"]
    assert cast.label("C1") == "Chị Bưu" and cast.label("ALL") == "mọi người"
    assert "C1: 彪姐 (female; cat gang boss)" in cast.prompt_notes()
    assert cast.matches(SEGS) and cast.used_audio


def test_unknown_speaker_and_missing_lines_become_question_marks():
    answer = _answer(lines=[{"id": 1, "speaker": "C7", "listener": "C1"}, {"id": 2, "speaker": "C1", "listener": "?"}])
    cast = parse_cast(answer, SEGS, used_audio=False)
    assert [(l.speaker, l.listener) for l in cast.lines] == [("?", "C1"), ("C1", "?"), ("?", "?")]
    assert cast.line_tags() == ["", "C1", ""]


@pytest.mark.parametrize("text", ["không phải json", json.dumps({"characters": [], "lines": []})])
def test_parse_cast_rejects_bad(text):
    with pytest.raises(BadResponse):
        parse_cast(text, SEGS, used_audio=False)


def test_save_and_load_roundtrip(tmp_path):
    cast = parse_cast(_answer(), SEGS, used_audio=True)
    path = tmp_path / "Phim.nhan-vat.json"
    path.write_text(cast.to_json(), encoding="utf-8")
    again = load_cast(path)
    assert again == cast and again.matches(SEGS)
    assert not again.matches(SEGS[:2])
    assert load_cast(tmp_path / "khong-co.json") is None


def test_cast_path_next_to_subtitle():
    assert cast_path_for(Path("a/Phim hay.zh.srt")) == Path("a/Phim hay.nhan-vat.json")
    assert cast_path_for(Path("a/Phim hay.zh-TW.srt")) == Path("a/Phim hay.nhan-vat.json")
    assert cast_path_for(Path("a/Phim.srt")) == Path("a/Phim.nhan-vat.json")


# ---------- dịch kèm người nói + bảng xưng hô ----------
def test_prompt_has_speaker_tags_cast_notes_and_fixed_address():
    req = BatchRequest(title="t", source_lang="zh", target_lang="vi", lines=("彪姐 是我们啊",),
                       max_chars=(20,), speakers=("C2→C1",), cast_notes="Characters: C1…",
                       address=(("C2", "C1", "chị", "em"),))
    p = build_user_prompt(req)
    assert "1. [C2→C1] [max 20 chars] 彪姐 是我们啊" in p
    assert "Characters: C1…" in p and "speaker→listener" in p
    assert 'C2→C1: calls the listener "chị", refers to self as "em"' in p


def test_parse_response_reads_address():
    text = json.dumps({"translations": [{"id": 1, "text": "Chị Bưu, bọn em đây"}], "names": [],
                       "address": [{"speaker": "C2", "listener": "C1", "call": "chị", "self": "em"},
                                   {"speaker": "C1", "listener": "", "call": "x", "self": "y"}]})
    assert parse_response(text, 1).address == {("C2", "C1"): ("chị", "em")}


class TaggingAI:
    name, uses_context = "Gemini", True

    def __init__(self):
        self.requests = []

    def translate_batch(self, req):
        self.requests.append(req)
        return BatchResult([f"vi:{l}" for l in req.lines], {}, {("C2", "C1"): ("chị", "em")} if not
                           self.requests[:-1] else {("C2", "C1"): ("mày", "tao")})


class NoAI:
    name, uses_context = "Google Dịch", False

    def translate_batch(self, req):
        return BatchResult(list(req.lines))


def test_engine_sends_speakers_and_locks_first_address_per_language():
    segs = [Segment(i, i + 1, f"line{i}") for i in range(6)]
    cast = Cast([Character("C1", "彪姐", "Chị Bưu", "female", "boss"), Character("C2", "牛多", "Ngưu Đa", "male", "x")],
                [Relation("C2", "C1", "underling")],
                [CastLine(s.start, s.end, s.text, "C2", "C1") for s in segs])
    ai = TaggingAI()
    engine = TranslationEngine(ai, NoAI(), batch_size=2)
    engine.translate(segs, "t", "zh", "vi", cast=cast)
    first, second, third = ai.requests
    assert first.speakers == ("C2→C1", "C2→C1") and "Relationships" in first.cast_notes
    assert first.address == ()
    assert second.address == (("C2", "C1", "chị", "em"),)   # chốt từ lô đầu
    assert third.address == (("C2", "C1", "chị", "em"),)    # lô 2 trả "mày/tao" nhưng không ghi đè
    engine.translate(segs, "t", "zh", "ko", cast=cast)
    assert ai.requests[3].address == ()                     # ngôn ngữ khác: bảng xưng hô riêng


def test_cast_ignored_when_line_count_differs():
    segs = [Segment(0, 1, "a"), Segment(1, 2, "b")]
    cast = Cast([Character("C1", "x", "X", "male", "r")], [], [CastLine(0, 1, "a", "C1", "ALL")])
    ai = TaggingAI()
    TranslationEngine(ai, NoAI()).translate(segs, "t", "zh", "vi", cast=cast)
    assert ai.requests[0].speakers == () and ai.requests[0].cast_notes == ""


def test_engine_analyze_cast_only_with_ai_and_swallows_errors():
    from app.services.translator.base import TranslatorError

    class Analyzer(TaggingAI):
        def __init__(self, fail=False):
            super().__init__()
            self.fail = fail

        def analyze_cast(self, title, segments, audio=None):
            if self.fail:
                raise TranslatorError("Gemini đang quá tải.")
            return Cast([Character("C1", "a", "A", "male", "r")], [], [])

    assert TranslationEngine(None, NoAI()).analyze_cast("t", SEGS) is None
    assert TranslationEngine(Analyzer(), NoAI()).analyze_cast("t", SEGS).characters[0].id == "C1"
    msgs = []
    assert TranslationEngine(Analyzer(fail=True), NoAI()).analyze_cast("t", SEGS, on_status=msgs.append) is None
    assert "quá tải" in msgs[0]
