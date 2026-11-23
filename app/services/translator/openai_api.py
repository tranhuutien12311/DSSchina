"""Bộ dịch OpenAI (cần key trả phí)."""

from __future__ import annotations

import re

from app.services.translator.base import (
    BadResponse, BatchRequest, BatchResult, InvalidKey, QuotaExceeded, TranslatorError,
)
from app.services.translator.http import HttpError, request_json
from app.services.translator.prompting import RESPONSE_SCHEMA, SYSTEM_PROMPT, build_user_prompt, parse_response

API = "https://api.openai.com/v1"
_MINI = re.compile(r"^gpt-(\d+(?:\.\d+)?)-mini$")


def pick_best_model(ids: list[str]) -> str | None:
    """Chọn model "gpt-X-mini" mới nhất (rẻ, đủ tốt cho dịch phụ đề)."""
    minis = [(float(m.group(1)), i) for i in ids if (m := _MINI.match(i))]
    if minis:
        return max(minis)[1]
    chat = sorted(i for i in ids if i.startswith("gpt-"))
    return chat[-1] if chat else None


def _map_error(exc: HttpError) -> TranslatorError:
    if exc.status == 401:
        return InvalidKey("API key OpenAI không hợp lệ.", exc.text[:500])
    if exc.status == 429:
        return QuotaExceeded("OpenAI hết hạn mức hoặc hết tiền trong tài khoản.", exc.text[:500])
    if exc.status == 404:
        return TranslatorError("Không tìm thấy model OpenAI — vào Cài đặt bấm “Kiểm tra key”.", exc.text[:500])
    return TranslatorError(f"OpenAI báo lỗi (HTTP {exc.status}).", exc.text[:500])


def list_models(api_key: str) -> list[str]:
    try:
        data = request_json(f"{API}/models", {"Authorization": f"Bearer {api_key}"}, timeout=30)
    except HttpError as exc:
        raise _map_error(exc) from exc
    return [m["id"] for m in data.get("data", [])]


class OpenAITranslator:
    name = "OpenAI"
    uses_context = True

    def __init__(self, api_key: str, model: str) -> None:
        self._key = api_key
        self._model = model

    def translate_batch(self, request: BatchRequest) -> BatchResult:
        body = {
            "model": self._model,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": build_user_prompt(request)}],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "subtitle_translation", "strict": True, "schema": RESPONSE_SCHEMA}},
        }
        try:
            data = request_json(f"{API}/chat/completions", {"Authorization": f"Bearer {self._key}"}, body)
        except HttpError as exc:
            raise _map_error(exc) from exc
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError) as exc:
            raise BadResponse("OpenAI trả về dữ liệu lạ.", str(data)[:300]) from exc
        if choice.get("message", {}).get("refusal"):
            raise BadResponse("OpenAI từ chối dịch đoạn này.", str(choice["message"]["refusal"])[:300])
        return parse_response(text, len(request.lines))
