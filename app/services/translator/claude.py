"""Bộ dịch Claude (Anthropic) — dùng SDK chính thức `anthropic`."""

from __future__ import annotations

import anthropic

from app.services.translator.base import (
    BadResponse, BatchRequest, BatchResult, InvalidKey, QuotaExceeded, TranslatorError,
)
from app.services.translator.prompting import RESPONSE_SCHEMA, SYSTEM_PROMPT, build_user_prompt, parse_response

DEFAULT_MODEL = "claude-opus-5-5"
# Model có cơ chế tự chuyển sang model dự phòng khi bị từ chối (server-side fallback)
_FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


def _client(api_key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key, timeout=180.0, max_retries=2)


def check_model(api_key: str, model: str) -> str:
    """Kiểm tra key + model; trả về tên hiển thị của model."""
    try:
        info = _client(api_key).models.retrieve(model)
    except anthropic.AuthenticationError as exc:
        raise InvalidKey("API key Claude không hợp lệ.", str(exc)) from exc
    except anthropic.PermissionDeniedError as exc:
        raise InvalidKey("API key Claude không có quyền dùng model này.", str(exc)) from exc
    except anthropic.NotFoundError as exc:
        raise TranslatorError(f"Không có model “{model}”.", str(exc)) from exc
    except anthropic.APIConnectionError as exc:
        raise TranslatorError("Lỗi mạng khi gọi Claude.", str(exc)) from exc
    except anthropic.APIStatusError as exc:
        raise TranslatorError(f"Claude báo lỗi (HTTP {exc.status_code}).", str(exc)) from exc
    return info.display_name or model


class ClaudeTranslator:
    name = "Claude"
    uses_context = True

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL) -> None:
        self._client = _client(api_key)
        self._model = model or DEFAULT_MODEL

    def translate_batch(self, request: BatchRequest) -> BatchResult:
        extra: dict = {}
        if self._model in _FALLBACK_MODELS:
            extra = {"betas": [_FALLBACK_BETA], "fallbacks": "default"}
        try:
            response = self._client.beta.messages.create(
                model=self._model,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                output_config={
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": RESPONSE_SCHEMA},
                },
                messages=[{"role": "user", "content": build_user_prompt(request)}],
                **extra,
            )
        except anthropic.AuthenticationError as exc:
            raise InvalidKey("API key Claude không hợp lệ.", str(exc)) from exc
        except anthropic.PermissionDeniedError as exc:
            raise InvalidKey("API key Claude không có quyền dùng model này.", str(exc)) from exc
        except anthropic.NotFoundError as exc:
            raise TranslatorError(f"Không có model Claude “{self._model}”.", str(exc)) from exc
        except anthropic.RateLimitError as exc:
            raise QuotaExceeded("Claude đang giới hạn lượt gọi hoặc hết hạn mức.", str(exc)) from exc
        except anthropic.APIConnectionError as exc:
            raise TranslatorError("Lỗi mạng khi gọi Claude.", str(exc)) from exc
        except anthropic.APIStatusError as exc:
            raise TranslatorError(f"Claude báo lỗi (HTTP {exc.status_code}).", str(exc)) from exc

        if response.stop_reason == "refusal":
            raise BadResponse("Claude từ chối dịch đoạn này.", str(response.stop_details))
        if response.stop_reason == "max_tokens":
            raise BadResponse("Bản dịch của Claude bị cắt giữa chừng.")
        text = next((b.text for b in response.content if b.type == "text"), "")
        return parse_response(text, len(request.lines))
