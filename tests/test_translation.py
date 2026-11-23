"""Phần dịch: câu lệnh, đọc kết quả, chia lô + ngữ cảnh, chuyển bộ dịch dự phòng, chọn model."""

import json

import pytest

from app.services.srt_writer import Segment
from app.services.translator import TranslationConfig, build_engine
from app.services.translator import gemini, openai_api
from app.services.translator.base import (
    BadResponse, BatchRequest, BatchResult, InvalidKey, QuotaExceeded, TranslatorError,
)
from app.services.translator.engine import TranslationEngine, parse_glossary
from app.services.translator.languages import same_language
from app.services.translator.prompting import build_user_prompt, parse_response


# ---------- câu lệnh + đọc kết quả ----------
def test_prompt_has_numbered_lines_title_glossary_and_context():
    req = BatchRequest(title="流浪猫老大", source_lang="zh", target_lang="vi", lines=("彪姐", "悬赏我"),
                       context=(("有人三千块买你的命", "Có người treo thưởng 3000 tệ lấy mạng chị"),),
                       glossary=(("彪姐", "chị Bưu"),))
    p = build_user_prompt(req)
    assert "1. 彪姐" in p and "2. 悬赏我" in p
    assert "流浪猫老大" in p and "彪姐 → chị Bưu" in p and "do NOT output them" in p
    assert "Vietnamese" in p and "Hán-Việt" in p and "exactly 2 items" in p


def test_parse_response_orders_by_id_and_reads_names():
    text = json.dumps({"translations": [{"id": 2, "text": " B "}, {"id": 1, "text": "A"}],
                       "names": [{"source": "彪姐", "target": "chị Bưu"}]})
    res = parse_response(text, 2)
    assert res.lines == ["A", "B"] and res.names == {"彪姐": "chị Bưu"}


def test_parse_response_accepts_code_fence():
    text = '```json\n{"translations":[{"id":1,"text":"x"}],"names":[]}\n```'
    assert parse_response(text, 1).lines == ["x"]


@pytest.mark.parametrize("text", [
    "not json",
    '{"translations": [{"id": 1, "text": "a"}], "names": []}',            # thiếu dòng 2
    '{"translations": [{"id": 1, "text": "a"}, {"id": 3, "text": "c"}]}',  # sai id
    '{"names": []}',
])
def test_parse_response_rejects_bad(text):
    with pytest.raises(BadResponse):
        parse_response(text, 2)


def test_glossary_parsing():
    assert parse_glossary("彪姐 = chị Bưu\n# ghi chú\nsai dòng\n小明=Tiểu Minh\n = x") == [
        ("彪姐", "chị Bưu"), ("小明", "Tiểu Minh")]


def test_same_language():
    assert same_language("zh", "zh") and same_language("yue", "zh") and not same_language("zh", "vi")


# ---------- bộ điều phối ----------
class FakeAI:
    name, uses_context = "Gemini", True

    def __init__(self, fail=None):
        self.requests: list[BatchRequest] = []
        self.fail = list(fail or [])  # lỗi ném lần lượt cho từng lần gọi

    def translate_batch(self, req):
        self.requests.append(req)
        if self.fail:
            err = self.fail.pop(0)
            if err:
                raise err
        names = {"彪姐": "chị Bưu"} if any("彪姐" in l for l in req.lines) else {}
        return BatchResult([f"vi:{l}" for l in req.lines], names)


class FakeGoogle:
    name, uses_context = "Google Dịch", False

    def __init__(self):
        self.calls = 0

    def translate_batch(self, req):
        self.calls += 1
        return BatchResult([f"gg:{l}" for l in req.lines])


def _segs(n):
    return [Segment(i, i + 1, f"line{i}" if i else "彪姐") for i in range(n)]


def test_batches_with_overlap_context_and_learned_names():
    ai, gg = FakeAI(), FakeGoogle()
    engine = TranslationEngine(ai, gg, glossary=[("小明", "Tiểu Minh")], batch_size=4, context_lines=2)
    out = engine.translate(_segs(10), "title", "zh", "vi")
    assert [len(r.lines) for r in ai.requests] == [4, 4, 2]
    second = ai.requests[1]
    assert second.context == (("line2", "vi:line2"), ("line3", "vi:line3"))  # 2 dòng cuối lô trước
    assert ("彪姐", "chị Bưu") in second.glossary and ("小明", "Tiểu Minh") in second.glossary
    assert [s.text for s in out.segments][:2] == ["vi:彪姐", "vi:line1"]
    assert [(s.start, s.end) for s in out.segments] == [(s.start, s.end) for s in _segs(10)]  # giữ mốc thời gian
    assert out.used == {"Gemini"} and gg.calls == 0 and not out.notes


def test_bad_response_retried_then_falls_back_for_that_batch_only():
    ai, gg = FakeAI(fail=[BadResponse("x"), BadResponse("x")]), FakeGoogle()
    out = TranslationEngine(ai, gg, batch_size=4).translate(_segs(8), "t", "zh", "vi")
    assert [s.text for s in out.segments][:4] == ["gg:彪姐", "gg:line1", "gg:line2", "gg:line3"]
    assert [s.text for s in out.segments][4:] == ["vi:line4", "vi:line5", "vi:line6", "vi:line7"]
    assert out.used == {"Gemini", "Google Dịch"} and out.notes


def test_one_bad_response_is_retried_silently():
    ai, gg = FakeAI(fail=[BadResponse("x")]), FakeGoogle()
    out = TranslationEngine(ai, gg, batch_size=4).translate(_segs(4), "t", "zh", "vi")
    assert gg.calls == 0 and out.used == {"Gemini"} and not out.notes


@pytest.mark.parametrize("err", [QuotaExceeded("Gemini đã hết lượt miễn phí."), InvalidKey("Key sai.")])
def test_quota_or_bad_key_switches_rest_and_later_languages_to_google(err):
    ai, gg = FakeAI(fail=[None, err]), FakeGoogle()
    engine = TranslationEngine(ai, gg, batch_size=4)
    out_vi = engine.translate(_segs(12), "t", "zh", "vi")
    out_en = engine.translate(_segs(4), "t", "zh", "en")
    assert len(ai.requests) == 2                      # không gọi AI nữa sau khi hết lượt
    assert out_vi.segments[0].text.startswith("vi:") and out_vi.segments[4].text.startswith("gg:")
    assert out_en.used == {"Google Dịch"}
    assert str(err) in out_vi.notes[0]


def test_network_error_falls_back_for_batch_but_keeps_ai():
    ai, gg = FakeAI(fail=[TranslatorError("Lỗi mạng")]), FakeGoogle()
    out = TranslationEngine(ai, gg, batch_size=4).translate(_segs(8), "t", "zh", "vi")
    assert out.segments[0].text.startswith("gg:") and out.segments[4].text.startswith("vi:")


def test_no_key_means_google_only():
    msgs = []
    engine = build_engine(TranslationConfig(provider="gemini", api_key=""), msgs.append)
    assert engine.primary_name == "Google Dịch" and msgs


def test_config_repr_hides_key():
    assert "SECRET" not in repr(TranslationConfig(api_key="SECRET-KEY"))


# ---------- chọn model ----------
def test_gemini_picks_newest_stable_flash():
    names = ["models/gemini-2.0-flash", "models/gemini-2.5-flash", "models/gemini-2.5-flash-lite",
             "models/gemini-3-flash-preview", "models/gemini-2.5-flash-image", "models/gemini-2.5-pro",
             "models/gemini-embedding-001"]
    assert gemini.pick_best_model(names) == "gemini-2.5-flash"
    assert gemini.pick_best_model(["models/gemini-3-flash-preview", "models/gemini-2.0-flash-lite"]) \
        == "gemini-3-flash-preview"
    assert gemini.pick_best_model(["models/gemini-flash-latest"]) == "gemini-flash-latest"
    assert gemini.pick_best_model(["models/gemini-2.5-pro"]) is None


def test_gemini_schema_conversion():
    s = gemini.to_gemini_schema({"type": "object", "additionalProperties": False,
                                 "properties": {"a": {"type": "array", "items": {"type": "integer"}}}})
    assert s == {"type": "OBJECT", "properties": {"a": {"type": "ARRAY", "items": {"type": "INTEGER"}}}}


def test_openai_picks_newest_mini():
    assert openai_api.pick_best_model(["gpt-4o", "gpt-4o-mini", "gpt-5-mini", "gpt-4.1-mini"]) == "gpt-5-mini"
    assert openai_api.pick_best_model(["gpt-4o"]) == "gpt-4o"
    assert openai_api.pick_best_model(["whisper-1"]) is None
