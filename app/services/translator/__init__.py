"""Bộ dịch phụ đề kiểu plugin.

Thứ tự: bộ dịch AI đã chọn (mặc định Gemini miễn phí) → Google Dịch miễn phí khi chưa có
key, hết lượt hoặc lỗi.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.services.common import CancelToken, StatusFn, UserError, no_status
from app.services.translator.base import InvalidKey, Translator, TranslatorError
from app.services.translator.engine import TranslationEngine, parse_glossary
from app.services.translator.google_free import GoogleFreeTranslator

PROVIDERS = {
    "gemini": "Gemini (miễn phí, khuyên dùng)",
    "openai": "OpenAI (trả phí)",
    "claude": "Claude (trả phí)",
    "google": "Chỉ dùng Google Dịch (không cần key)",
}


@dataclass(frozen=True)
class TranslationConfig:
    provider: str = "gemini"
    api_key: str = field(default="", repr=False)  # repr=False: key không bao giờ lọt vào log
    model: str = ""
    glossary: str = ""


def build_engine(config: TranslationConfig, on_status: StatusFn = no_status,
                 cancel: CancelToken | None = None) -> TranslationEngine:
    primary: Translator | None = None
    key = config.api_key.strip()
    if config.provider != "google" and not key:
        on_status(f"Chưa có API key cho {config.provider} — dịch bằng Google Dịch.")
    elif config.provider == "gemini":
        from app.services.translator.gemini import GeminiTranslator
        primary = GeminiTranslator(key, config.model or "gemini-flash-latest", on_status, cancel)
    elif config.provider == "openai":
        from app.services.translator.openai_api import OpenAITranslator
        primary = OpenAITranslator(key, config.model or "gpt-4o-mini")
    elif config.provider == "claude":
        from app.services.translator.claude import DEFAULT_MODEL, ClaudeTranslator
        primary = ClaudeTranslator(key, config.model or DEFAULT_MODEL)
    return TranslationEngine(primary, GoogleFreeTranslator(), parse_glossary(config.glossary))


def check_key(provider: str, api_key: str, model: str = "") -> tuple[str, str]:
    """Kiểm tra key; trả về (model nên dùng, lời báo). Ném UserError nếu key sai."""
    key = api_key.strip()
    if not key:
        raise UserError("Hãy nhập API key trước.")
    try:
        if provider == "gemini":
            from app.services.translator import gemini
            names = gemini.list_models(key)
            best = model if model and any(n.endswith("/" + model) for n in names) else gemini.pick_best_model(names)
            if not best:
                raise UserError("Key đúng nhưng không tìm thấy model Gemini Flash nào dùng được.")
            return best, f"Key Gemini hợp lệ. Dùng model: {best}"
        if provider == "openai":
            from app.services.translator import openai_api
            ids = openai_api.list_models(key)
            best = model if model in ids else openai_api.pick_best_model(ids)
            if not best:
                raise UserError("Key đúng nhưng không thấy model GPT nào.")
            return best, f"Key OpenAI hợp lệ. Dùng model: {best}"
        if provider == "claude":
            from app.services.translator import claude
            chosen = model or claude.DEFAULT_MODEL
            label = claude.check_model(key, chosen)
            return chosen, f"Key Claude hợp lệ. Dùng model: {label} ({chosen})"
    except TranslatorError as exc:
        raise UserError(str(exc), detail=exc.detail) from exc
    raise UserError("Google Dịch không cần key.")


__all__ = ["PROVIDERS", "TranslationConfig", "build_engine", "check_key", "InvalidKey"]
