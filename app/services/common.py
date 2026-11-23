"""Kiểu dùng chung cho mọi service (không phụ thuộc Qt)."""

from __future__ import annotations

import threading
from typing import Callable

# Tiến độ 0–100, hoặc None khi chưa biết tổng (thanh chạy liên tục)
ProgressFn = Callable[[float | None], None]
# Thông báo ngắn hiện ở nhật ký
StatusFn = Callable[[str], None]


def no_progress(_: float | None) -> None:
    pass


def no_status(_: str) -> None:
    pass


class UserError(Exception):
    """Lỗi có lời giải thích tiếng Việt, hiện thẳng cho người dùng.

    `detail`: thông báo kỹ thuật gốc (hiện ở mục "Chi tiết kỹ thuật").
    `code`: mã để giao diện đưa ra nút xử lý phù hợp, ví dụ "edge_locked".
    """

    def __init__(self, message: str, detail: str = "", code: str = "") -> None:
        super().__init__(message)
        self.detail = detail
        self.code = code


# Mã lỗi dùng chung giữa service và giao diện
ERR_EDGE_LOCKED = "edge_locked"
ERR_EDGE_DECRYPT = "edge_decrypt"


class Cancelled(Exception):
    """Người dùng bấm Huỷ."""


class CancelToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise Cancelled()
