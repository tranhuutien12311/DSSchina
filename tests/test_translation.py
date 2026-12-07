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


# ---------- nhiều ngôn ngữ + độ dài câu dịch ----------
def test_language_list_is_large_unique_and_has_dubbing_codes():
    from app.services.translator import languages
    codes = [l.code for l in languages.TARGET_LANGUAGES]
    assert len(codes) >= 30 and len(set(codes)) == len(codes)
    for code in ("vi", "en", "zh", "zh-TW", "ja", "ko", "th", "id", "fil", "es"):
        assert languages.is_target(code)
    assert languages.get("fil").google_code == "tl"
    assert languages.ordered(["en", "zz", "vi"]) == ["vi", "en"]
    assert languages.get("ja").display == "Tiếng Nhật — 日本語"


def test_traditional_chinese_still_translated_from_simplified_source():
    assert same_language("zh", "zh")
    assert not same_language("zh", "zh-TW")


def test_char_budget_by_duration_and_script():
    from app.services.translator.engine import char_budget
    assert char_budget(2.0, "vi") == 34
    assert char_budget(2.0, "ja") == 18      # chữ Nhật đọc chậm hơn
    assert char_budget(0.2, "vi") == 8       # tối thiểu


def test_prompt_shows_budget_per_line_and_language_hint():
    ai = FakeAI()
    TranslationEngine(ai, FakeGoogle()).translate([Segment(0, 2, "救命"), Segment(2, 3, "好")], "t", "zh", "ko")
    req = ai.requests[0]
    assert req.max_chars == (18, 9)
    p = build_user_prompt(req)
    assert "1. [max 18 chars] 救命" in p and "반말" in p


def test_fallback_note_names_the_lines():
    ai, gg = FakeAI(fail=[None, QuotaExceeded("Gemini đã hết lượt miễn phí.")]), FakeGoogle()
    out = TranslationEngine(ai, gg, batch_size=4).translate(_segs(12), "t", "zh", "vi")
    assert "Từ dòng 5 trở đi" in out.notes[0]
    ai, gg = FakeAI(fail=[TranslatorError("Lỗi mạng")]), FakeGoogle()
    out = TranslationEngine(ai, gg, batch_size=4).translate(_segs(8), "t", "zh", "vi")
    assert "Dòng 1–4 dịch bằng Google Dịch" in out.notes[0]


# ---------- Gemini quá tải (503) ----------
def _ok_body(n):
    text = json.dumps({"translations": [{"id": i, "text": f"t{i}"} for i in range(1, n + 1)], "names": []})
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


def _gemini(monkeypatch, overloaded: set[str] = frozenset(), quota: set[str] = frozenset(),
            hanging: set[str] = frozenset()):
    from app.services.translator.http import HttpError
    monkeypatch.setattr(gemini, "_COOLDOWN", {})   # mỗi test bắt đầu không có model nào bị bỏ qua
    calls = []

    def fake_request_json(url, headers, body=None, timeout=120):
        if url.endswith("/models?pageSize=1000"):
            return {"models": [{"name": f"models/{m}", "supportedGenerationMethods": ["generateContent"]}
                               for m in ("gemini-3.8-flash", "gemini-3.5-flash", "gemini-2.5-flash",
                                         "gemini-3.5-flash-lite", "gemini-2.5-flash-image")]}
        model = url.split("/models/")[1].split(":")[0]
        calls.append(model)
        if model in overloaded:
            raise HttpError(503, '{"error": {"message": "high demand"}}')
        if model in quota:
            raise HttpError(429, '{"error": {"details": [{"quotaId": '
                                 '"GenerateRequestsPerDayPerProjectPerModel-FreeTier"}, {"retryDelay": "20s"}]}}')
        if model in hanging:
            raise TranslatorError("Lỗi mạng khi gọi bộ dịch — kiểm tra kết nối.", "timed out")
        return _ok_body(2)
    monkeypatch.setattr(gemini, "request_json", fake_request_json)
    msgs = []
    tr = gemini.GeminiTranslator("k", "gemini-3.8-flash", msgs.append)
    tr._sleep = lambda s: None
    return tr, calls, msgs


def test_rank_models_best_first_aliases_last():
    names = ["models/gemini-2.5-flash", "models/gemini-3.5-flash-lite", "models/gemini-3.8-flash",
             "models/gemini-flash-latest", "models/gemini-3-flash-preview", "models/gemini-2.5-flash-tts"]
    assert gemini.rank_models(names) == ["gemini-3.8-flash", "gemini-2.5-flash", "gemini-3-flash-preview",
                                         "gemini-3.5-flash-lite", "gemini-flash-latest"]


_REQ = BatchRequest(title="t", source_lang="zh", target_lang="vi", lines=("一", "二"))


def test_overloaded_model_retried_then_switches_and_remembers(monkeypatch):
    tr, calls, msgs = _gemini(monkeypatch, overloaded={"gemini-3.8-flash"})
    assert tr.translate_batch(_REQ).lines == ["t1", "t2"]
    assert calls == ["gemini-3.8-flash"] * 2 + ["gemini-3.5-flash"]   # 1 lần + 1 lần thử lại, rồi đổi
    assert tr.model == "gemini-3.5-flash" and any("chuyển sang gemini-3.5-flash" in m for m in msgs)
    tr.translate_batch(_REQ)
    assert calls[-1] == "gemini-3.5-flash" and len(calls) == 4            # lô sau dùng luôn model mới


def test_overloaded_model_skipped_by_next_job(monkeypatch):
    tr, calls, _ = _gemini(monkeypatch, overloaded={"gemini-3.8-flash"})
    tr.translate_batch(_REQ)
    new_job = gemini.GeminiTranslator("k", "gemini-3.8-flash")       # lần chạy sau, model đã lưu là 3.8
    new_job.translate_batch(_REQ)
    assert calls[-1] == "gemini-3.5-flash" and calls.count("gemini-3.8-flash") == 2   # không thử lại 3.8


def test_daily_quota_is_per_model_so_switch_model(monkeypatch):
    tr, calls, msgs = _gemini(monkeypatch, quota={"gemini-3.8-flash"})
    assert tr.translate_batch(_REQ).lines == ["t1", "t2"]
    assert calls == ["gemini-3.8-flash", "gemini-3.5-flash"]          # không chờ, đổi ngay
    assert any("hết lượt miễn phí hôm nay — chuyển sang" in m for m in msgs)


def test_hanging_model_switches_without_retry(monkeypatch):
    tr, calls, _ = _gemini(monkeypatch, hanging={"gemini-3.8-flash"})
    assert tr.translate_batch(_REQ).lines == ["t1", "t2"]
    assert calls == ["gemini-3.8-flash", "gemini-3.5-flash"]


def test_all_models_quota_raises_quota_exceeded(monkeypatch):
    tr, calls, _ = _gemini(monkeypatch, quota={"gemini-3.8-flash", "gemini-3.5-flash", "gemini-2.5-flash",
                                               "gemini-3.5-flash-lite"})
    with pytest.raises(QuotaExceeded, match="mọi model"):
        tr.translate_batch(_REQ)


def test_all_models_broken_raises_for_google_fallback(monkeypatch):
    tr, calls, _ = _gemini(monkeypatch, overloaded={"gemini-3.8-flash", "gemini-3.5-flash"},
                           quota={"gemini-2.5-flash"}, hanging={"gemini-3.5-flash-lite"})
    with pytest.raises(TranslatorError, match="tạm thời không dùng được") as info:
        tr.translate_batch(_REQ)
    assert not isinstance(info.value, QuotaExceeded)                  # còn model chỉ quá tải → lô sau thử lại AI
    assert len(set(calls)) == 4
