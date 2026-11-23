"""Bộ dịch Gemini (Google AI Studio — có gói miễn phí)."""

from __future__ import annotations

import re
import time
from typing import Any, Callable

from app.services.common import CancelToken
from app.services.translator.base import (
    BadResponse, BatchRequest, BatchResult, InvalidKey, QuotaExceeded, TranslatorError,
)
from app.services.translator.http import HttpError, request_json
from app.services.translator.prompting import RESPONSE_SCHEMA, SYSTEM_PROMPT, build_user_prompt, parse_response

API = "https://generativelanguage.googleapis.com/v1beta"
_MAX_WAIT_SECONDS = 65  # hết lượt/phút thì chờ; lâu hơn (hết lượt/ngày) thì chuyển bộ dịch
_EXCLUDE = ("image", "tts", "audio", "live", "embedding", "thinking", "8b", "native", "robotics", "computer")
_VERSION = re.compile(r"^gemini-(\d+(?:\.\d+)?)-flash(.*)$")


def to_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """JSON Schema → kiểu schema của Gemini (TYPE viết hoa, không có additionalProperties)."""
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "additionalProperties":
            continue
        if key == "type":
            out[key] = str(value).upper()
        elif key == "properties":
            out[key] = {k: to_gemini_schema(v) for k, v in value.items()}
        elif key == "items":
            out[key] = to_gemini_schema(value)
        else:
            out[key] = value
    return out


def pick_best_model(names: list[str]) -> str | None:
    """Chọn model Flash mới nhất, ưu tiên bản chính thức (không preview/exp), không phải bản lite."""
    best: tuple | None = None
    best_name = None
    for full in names:
        name = full.removeprefix("models/")
        if any(x in name for x in _EXCLUDE):
            continue
        m = _VERSION.match(name)
        if not m:
            continue
        suffix = m.group(2)
        stable = not any(x in suffix for x in ("preview", "exp"))
        not_lite = "lite" not in suffix
        clean = suffix in ("", "-latest", "-001", "-002")
        score = (not_lite, stable, float(m.group(1)), clean)
        if best is None or score > best:
            best, best_name = score, name
    if best_name:
        return best_name
    return "gemini-flash-latest" if any(n.removeprefix("models/") == "gemini-flash-latest" for n in names) else None


def list_models(api_key: str) -> list[str]:
    try:
        data = request_json(f"{API}/models?pageSize=1000", {"x-goog-api-key": api_key}, timeout=30)
    except HttpError as exc:
        raise _map_error(exc) from exc
    return [m["name"] for m in data.get("models", [])
            if "generateContent" in (m.get("supportedGenerationMethods") or [])]


def _retry_delay_seconds(text: str) -> float | None:
    m = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', text)
    return float(m.group(1)) if m else None


def _map_error(exc: HttpError) -> TranslatorError:
    low = exc.text.lower()
    if exc.status == 429:
        return QuotaExceeded("Gemini đã hết lượt miễn phí.", exc.text[:500])
    if exc.status in (401, 403) or "api_key_invalid" in low or "api key not valid" in low:
        return InvalidKey("API key Gemini không hợp lệ.", exc.text[:500])
    if exc.status == 404:
        return TranslatorError("Không tìm thấy model Gemini — vào Cài đặt bấm “Kiểm tra key”.", exc.text[:500])
    return TranslatorError(f"Gemini báo lỗi (HTTP {exc.status}).", exc.text[:500])


class GeminiTranslator:
    name = "Gemini"
    uses_context = True

    def __init__(self, api_key: str, model: str, on_status: Callable[[str], None] | None = None,
                 cancel: CancelToken | None = None) -> None:
        self._key = api_key
        self._model = model.removeprefix("models/")
        self._on_status = on_status or (lambda _: None)
        self._cancel = cancel or CancelToken()

    def translate_batch(self, request: BatchRequest) -> BatchResult:
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": build_user_prompt(request)}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "responseSchema": to_gemini_schema(RESPONSE_SCHEMA)},
        }
        url = f"{API}/models/{self._model}:generateContent"
        for attempt in range(2):
            try:
                data = request_json(url, {"x-goog-api-key": self._key}, body)
                break
            except HttpError as exc:
                delay = _retry_delay_seconds(exc.text) if exc.status == 429 else None
                per_day = "perday" in exc.text.lower().replace("_", "").replace(" ", "")
                if attempt == 0 and delay is not None and delay <= _MAX_WAIT_SECONDS and not per_day:
                    self._on_status(f"Gemini hết lượt trong phút này — chờ {delay:.0f} giây rồi dịch tiếp…")
                    self._sleep(delay + 1)
                    continue
                raise _map_error(exc) from exc
        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "không rõ")
            raise BadResponse(f"Gemini không trả bản dịch (lý do: {reason}).", str(data)[:300])
        parts = (candidates[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        return parse_response(text, len(request.lines))

    def _sleep(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._cancel.check()
            time.sleep(0.25)
