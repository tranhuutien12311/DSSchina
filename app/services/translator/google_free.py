"""Google Dịch miễn phí — dự phòng khi chưa có key hoặc AI hết lượt.

Không hiểu ngữ cảnh/thuật ngữ như AI, nhưng không cần key.

Cổng chính: translate.googleapis.com (client=gtx), trả JSON. Cổng trang web cũ mà
deep-translator dùng (translate.google.com/m) bị Google chặn 429 ngay từ yêu cầu đầu tiên
(thấy trên máy người dùng 2026-11) → chỉ còn làm dự phòng cuối.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

from app.services.translator import languages
from app.services.translator.base import BatchRequest, BatchResult, TranslatorError

_GTX_URL = "https://translate.googleapis.com/translate_a/single"
_MAX_CHARS = 4500   # mỗi lần gọi; lô dài hơn thì chia nhỏ
_RETRIES = 3        # 429 / lỗi mạng thoáng qua → chờ rồi thử lại


def parse_gtx(payload: object) -> str:
    """Ghép các mẩu bản dịch trong JSON trả về: [[["bản dịch", "gốc", ...], ...], ...]."""
    try:
        chunks = payload[0]  # type: ignore[index]
        return "".join(c[0] for c in chunks if c and isinstance(c[0], str))
    except (TypeError, IndexError, KeyError) as exc:
        raise TranslatorError("Google Dịch trả về dữ liệu lạ.", str(payload)[:200]) from exc


def split_chunks(lines: list[str], max_chars: int = _MAX_CHARS) -> list[list[str]]:
    """Chia danh sách dòng thành các nhóm, mỗi nhóm ghép lại không quá max_chars."""
    groups: list[list[str]] = [[]]
    size = 0
    for line in lines:
        if groups[-1] and size + len(line) + 1 > max_chars:
            groups.append([])
            size = 0
        groups[-1].append(line)
        size += len(line) + 1
    return groups


class GoogleFreeTranslator:
    name = "Google Dịch"
    uses_context = False

    def __init__(self, sleep=time.sleep) -> None:
        self._sleep = sleep  # để test không phải chờ thật

    def translate_batch(self, request: BatchRequest) -> BatchResult:
        target = languages.get(request.target_lang)
        source = languages.google_source_code(request.source_lang)
        tl = target.google_code if target else request.target_lang
        out: list[str] = []
        for group in split_chunks(list(request.lines)):
            out.extend(self._translate_lines(group, source, tl))
        return BatchResult(out)

    # ---------- nội bộ ----------
    def _translate_lines(self, lines: list[str], source: str, target: str) -> list[str]:
        try:
            parts = self._gtx("\n".join(lines), source, target).split("\n")
            if len(parts) == len(lines):
                return [p.strip() for p in parts]
            # Lệch số dòng (hiếm) → dịch từng dòng để giữ đúng mốc thời gian
            return [self._gtx(line, source, target).strip() or line for line in lines]
        except TranslatorError as gtx_error:
            return self._deep_translator(lines, source, target, gtx_error)

    def _gtx(self, text: str, source: str, target: str) -> str:
        if not text.strip():
            return text
        query = urllib.parse.urlencode({"client": "gtx", "sl": source, "tl": target, "dt": "t"})
        body = urllib.parse.urlencode({"q": text}).encode("utf-8")
        last: Exception | None = None
        for attempt in range(_RETRIES):
            req = urllib.request.Request(
                f"{_GTX_URL}?{query}", data=body, method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
                         "User-Agent": "Mozilla/5.0"})
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return parse_gtx(json.loads(resp.read().decode("utf-8")))
            except urllib.error.HTTPError as exc:
                last = exc
                if exc.code not in (429, 500, 502, 503):
                    break
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                last = exc
            self._sleep(2 ** attempt)  # 1, 2, 4 giây
        raise TranslatorError("Google Dịch lỗi hoặc mất mạng.", str(last))

    @staticmethod
    def _deep_translator(lines: list[str], source: str, target: str, gtx_error: TranslatorError) -> list[str]:
        """Dự phòng cuối: cổng trang web qua deep-translator."""
        try:
            from deep_translator import GoogleTranslator

            translator = GoogleTranslator(source=source, target=target)
            return [(translator.translate(line) or line).strip() for line in lines]
        except Exception as exc:  # deep-translator ném cả lỗi mạng của requests
            raise TranslatorError(
                "Google Dịch lỗi hoặc mất mạng.",
                f"Cổng chính: {gtx_error.detail or gtx_error} | Cổng dự phòng: {exc}") from exc
