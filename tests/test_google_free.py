"""Bộ dịch Google miễn phí — không gọi mạng thật (giả urlopen)."""

import io
import json
import urllib.error

import pytest

from app.services.translator import google_free
from app.services.translator.base import BatchRequest, TranslatorError
from app.services.translator.google_free import GoogleFreeTranslator, parse_gtx, split_chunks


def _req(lines):
    return BatchRequest(title="t", source_lang="zh", target_lang="vi", lines=tuple(lines),
                        context=(), glossary=())


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _gtx_body(text):
    # Định dạng thật: mỗi mẩu ["bản dịch", "gốc", ...]; Google chia mẩu theo câu
    pieces = [[p, "x", None] for p in text.split("|")]
    return FakeResp(json.dumps([pieces, None, "zh-CN"]).encode("utf-8"))


def test_parse_real_shape():
    payload = [[["Ai đó mua mạng bạn\n", "有人…", None], ["Chị Bưu, là chúng tôi", "彪姐…", None]], None, "zh-CN"]
    assert parse_gtx(payload) == "Ai đó mua mạng bạn\nChị Bưu, là chúng tôi"
    with pytest.raises(TranslatorError):
        parse_gtx({"error": 1})


def test_split_chunks_keeps_all_lines_in_order():
    lines = [f"dòng {i} " + "字" * 50 for i in range(300)]
    groups = split_chunks(lines, max_chars=1000)
    assert [l for g in groups for l in g] == lines
    assert all(len("\n".join(g)) <= 1000 for g in groups)


def test_batch_translated_line_by_line_mapping(monkeypatch):
    calls = []

    def fake_urlopen(req, timeout):
        calls.append(req.full_url)
        return _gtx_body("Một\n|Hai")
    monkeypatch.setattr(google_free.urllib.request, "urlopen", fake_urlopen)
    result = GoogleFreeTranslator(sleep=lambda s: None).translate_batch(_req(["一", "二"]))
    assert result.lines == ["Một", "Hai"]
    assert len(calls) == 1 and "tl=vi" in calls[0] and "sl=zh-CN" in calls[0]
    assert "q=" not in calls[0]  # nội dung gửi trong thân POST, không nằm trên URL


def test_429_retried_then_succeeds(monkeypatch):
    attempts = {"n": 0}

    def fake_urlopen(req, timeout):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise urllib.error.HTTPError(req.full_url, 429, "Too Many", {}, None)
        return _gtx_body("Xin chào")
    monkeypatch.setattr(google_free.urllib.request, "urlopen", fake_urlopen)
    waits = []
    assert GoogleFreeTranslator(sleep=waits.append).translate_batch(_req(["你好"])).lines == ["Xin chào"]
    assert waits == [1, 2]


def test_both_gateways_down_raises_clear_error(monkeypatch):
    def fake_urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many", {}, None)
    monkeypatch.setattr(google_free.urllib.request, "urlopen", fake_urlopen)

    class Broken:
        def __init__(self, **kw):
            pass

        def translate(self, text):
            raise RuntimeError("429 web")
    import deep_translator
    monkeypatch.setattr(deep_translator, "GoogleTranslator", Broken)
    with pytest.raises(TranslatorError) as info:
        GoogleFreeTranslator(sleep=lambda s: None).translate_batch(_req(["你好"]))
    assert "Cổng chính" in info.value.detail and "Cổng dự phòng" in info.value.detail
