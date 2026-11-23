"""Gọi API JSON qua HTTPS bằng thư viện chuẩn (không thêm phụ thuộc).

Key luôn được gửi trong header, không bao giờ nằm trên URL (tránh lọt vào nhật ký).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from app.services.translator.base import TranslatorError


class HttpError(Exception):
    def __init__(self, status: int, text: str, headers: dict[str, str] | None = None) -> None:
        super().__init__(f"HTTP {status}: {text[:300]}")
        self.status = status
        self.text = text
        self.headers = headers or {}


def request_json(url: str, headers: dict[str, str], body: dict[str, Any] | None = None,
                 timeout: float = 120) -> dict[str, Any]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json", "User-Agent": "DSSchina",
                                          **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", "replace") if exc.fp else ""
        raise HttpError(exc.code, text, dict(exc.headers or {})) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise TranslatorError("Lỗi mạng khi gọi bộ dịch — kiểm tra kết nối.", str(exc)) from exc
    except ValueError as exc:
        raise TranslatorError("Bộ dịch trả về dữ liệu lỗi.", str(exc)) from exc
