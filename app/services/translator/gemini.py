"""Bộ dịch Gemini (Google AI Studio — có gói miễn phí)."""

from __future__ import annotations

import base64
import re
import time
from typing import Any, Callable, Sequence

from app.services.common import CancelToken
from app.services.translator.base import (
    BadResponse, BatchRequest, BatchResult, InvalidKey, QuotaExceeded, TranslatorError,
)
from app.services.srt_writer import Segment
from app.services.translator.cast import (
    CAST_SCHEMA, CAST_SYSTEM_PROMPT, Cast, build_cast_prompt, parse_cast,
)
from app.services.translator.http import HttpError, request_json
from app.services.translator.prompting import RESPONSE_SCHEMA, SYSTEM_PROMPT, build_user_prompt, parse_response

API = "https://generativelanguage.googleapis.com/v1beta"
_MAX_WAIT_SECONDS = 65  # hết lượt/phút thì chờ; lâu hơn (hết lượt/ngày) thì chuyển bộ dịch
# Đo thật trên máy người dùng (2026-11-23): model mới nhất hay bị "high demand" (503) hoặc treo tới hết
# thời gian chờ, và hạn mức miễn phí tính THEO NGÀY, RIÊNG TỪNG MODEL ("...PerDayPerProjectPerModel-FreeTier")
# trong khi các model khác vẫn chạy → model nào hỏng thì đổi ngay sang model kế tiếp, và nhớ để bỏ qua nó.
_OVERLOADED = (500, 503, 504)
_OVERLOAD_WAITS = (2,)     # thử lại cùng model một lần sau bấy nhiêu giây, rồi đổi model
_MAX_MODELS = 6            # thử tối đa bấy nhiêu model cho một lần gọi
OVERLOAD_COOLDOWN = 10 * 60      # model quá tải / treo: bỏ qua 10 phút
QUOTA_COOLDOWN = 6 * 60 * 60     # model hết lượt trong ngày: bỏ qua 6 giờ
# model → thời điểm (time.monotonic) được dùng lại; chung cho cả app trong một lần mở
_COOLDOWN: dict[str, float] = {}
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


def rank_models(names: list[str]) -> list[str]:
    """Các model Flash dùng được, tốt nhất trước: không lite > chính thức > mới hơn > tên gọn."""
    scored = []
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
        scored.append(((not_lite, stable, float(m.group(1)), clean), name))
    ranked = [name for _, name in sorted(scored, reverse=True)]
    for alias in ("gemini-flash-latest", "gemini-flash-lite-latest"):  # bí danh, để cuối cùng
        if any(n.removeprefix("models/") == alias for n in names):
            ranked.append(alias)
    return ranked


def pick_best_model(names: list[str]) -> str | None:
    """Chọn model Flash mới nhất, ưu tiên bản chính thức (không preview/exp), không phải bản lite."""
    ranked = rank_models(names)
    return ranked[0] if ranked else None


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
        self._backups: list[str] | None = None  # lấy danh sách model khi cần lần đầu

    @property
    def model(self) -> str:
        return self._model

    def translate_batch(self, request: BatchRequest) -> BatchResult:
        body = {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": [{"text": build_user_prompt(request)}]}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "responseSchema": to_gemini_schema(RESPONSE_SCHEMA)},
        }
        return parse_response(self._generate(body), len(request.lines))

    def analyze_cast(self, title: str, segments: Sequence[Segment], audio: bytes | None = None,
                     audio_mime: str = "audio/mp3") -> Cast:
        """Một lượt cho cả video: nhân vật, quan hệ, ai nói câu nào với ai (nghe âm thanh nếu có)."""
        parts: list[dict[str, Any]] = []
        if audio:
            parts.append({"inline_data": {"mime_type": audio_mime, "data": base64.b64encode(audio).decode("ascii")}})
        parts.append({"text": build_cast_prompt(title, segments, with_audio=bool(audio))})
        body = {
            "systemInstruction": {"parts": [{"text": CAST_SYSTEM_PROMPT}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseMimeType": "application/json",
                                 "responseSchema": to_gemini_schema(CAST_SCHEMA)},
        }
        return parse_cast(self._generate(body, timeout=180), segments, used_audio=bool(audio))

    # ---------- gọi API: thử lại khi quá tải, đổi model dự phòng ----------
    def _generate(self, body: dict[str, Any], timeout: float = 90) -> str:
        tried: list[str] = []
        all_quota = True
        last: _ModelUnavailable | None = None
        if _cooling(self._model):
            nxt = self._next_model(tried)
            if nxt is not None:
                self._model = nxt
        while True:
            tried.append(self._model)
            try:
                return self._generate_with(self._model, body, timeout)
            except _ModelUnavailable as exc:
                last = exc
                all_quota = all_quota and exc.quota
                _COOLDOWN[self._model] = time.monotonic() + (QUOTA_COOLDOWN if exc.quota else OVERLOAD_COOLDOWN)
                nxt = self._next_model(tried) if len(tried) < _MAX_MODELS else None
                if nxt is None:
                    break
                self._on_status(f"Gemini {self._model} {exc.reason} — chuyển sang {nxt}.")
                self._model = nxt  # giữ model này cho các lô / ngôn ngữ sau
        names = ", ".join(tried)
        if all_quota:
            raise QuotaExceeded(f"Gemini đã hết lượt miễn phí hôm nay ở mọi model đã thử ({names}).",
                                last.detail if last else "")
        raise TranslatorError(f"Gemini tạm thời không dùng được ({names}).", last.detail if last else "")

    def _next_model(self, tried: list[str]) -> str | None:
        """Model tốt nhất kế tiếp chưa thử và không đang bị bỏ qua (quá tải / hết lượt)."""
        if self._backups is None:
            try:
                self._backups = rank_models(list_models(self._key))
            except TranslatorError:
                self._backups = []
        return next((m for m in self._backups if m not in tried and not _cooling(m)), None)

    def _generate_with(self, model: str, body: dict[str, Any], timeout: float) -> str:
        url = f"{API}/models/{model}:generateContent"
        overload_try = 0
        waited_quota = False
        while True:
            try:
                data = request_json(url, {"x-goog-api-key": self._key}, body, timeout=timeout)
                break
            except HttpError as exc:
                if exc.status in _OVERLOADED:
                    if overload_try >= len(_OVERLOAD_WAITS):
                        raise _ModelUnavailable("đang quá tải", exc.text[:300]) from exc
                    wait = _OVERLOAD_WAITS[overload_try]
                    overload_try += 1
                    self._on_status(f"Gemini {model} đang quá tải — chờ {wait} giây rồi thử lại…")
                    self._sleep(wait)
                    continue
                if exc.status == 429:
                    delay = _retry_delay_seconds(exc.text)
                    per_day = "perday" in exc.text.lower().replace("_", "").replace(" ", "")
                    if not waited_quota and delay is not None and delay <= _MAX_WAIT_SECONDS and not per_day:
                        waited_quota = True
                        self._on_status(f"Gemini hết lượt trong phút này — chờ {delay:.0f} giây rồi làm tiếp…")
                        self._sleep(delay + 1)
                        continue
                    # Hết lượt trong ngày: chỉ riêng model này — model khác vẫn còn lượt
                    raise _ModelUnavailable("đã hết lượt miễn phí hôm nay", exc.text[:300], quota=True) from exc
                raise _map_error(exc) from exc
            except TranslatorError as exc:  # treo tới hết thời gian chờ / lỗi mạng giữa chừng
                raise _ModelUnavailable("không phản hồi", exc.detail or str(exc)) from exc
        candidates = data.get("candidates") or []
        if not candidates:
            reason = (data.get("promptFeedback") or {}).get("blockReason", "không rõ")
            raise BadResponse(f"Gemini không trả kết quả (lý do: {reason}).", str(data)[:300])
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))

    def _sleep(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self._cancel.check()
            time.sleep(0.25)


class _ModelUnavailable(TranslatorError):
    """Riêng model này đang không dùng được (quá tải / treo / hết lượt ngày) — nên đổi model."""

    def __init__(self, reason: str, detail: str = "", quota: bool = False) -> None:
        super().__init__(f"Gemini {reason}.", detail)
        self.reason = reason
        self.quota = quota


def _cooling(model: str) -> bool:
    return _COOLDOWN.get(model, 0.0) > time.monotonic()
