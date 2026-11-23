"""Chạy việc nặng ở luồng nền (QThreadPool) để giao diện không bị treo."""

from __future__ import annotations

import logging
import time
import traceback
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, Signal

from app.services.common import CancelToken, Cancelled, UserError

log = logging.getLogger(__name__)

INDETERMINATE = -1.0  # giá trị progress khi chưa biết tổng


class TaskSignals(QObject):
    step = Signal(str)
    progress = Signal(float)
    log = Signal(str)
    finished = Signal(object)
    failed = Signal(str, str, str)  # lời giải thích, chi tiết kỹ thuật, mã lỗi
    cancelled = Signal()


class SignalReporter:
    """Chuyển tiến độ từ luồng nền về giao diện; giảm tần suất để UI mượt."""

    _MIN_INTERVAL = 0.1

    def __init__(self, signals: TaskSignals) -> None:
        self._signals = signals
        self._last_time = 0.0
        self._last_value: float | None = -2.0

    def step(self, text: str) -> None:
        self._last_value = -2.0  # bước mới → luôn gửi giá trị đầu tiên
        self._signals.step.emit(text)

    def log(self, text: str) -> None:
        self._signals.log.emit(text)

    def progress(self, percent: float | None) -> None:
        value = INDETERMINATE if percent is None else max(0.0, min(100.0, percent))
        now = time.monotonic()
        changed_mode = (value == INDETERMINATE) != (self._last_value == INDETERMINATE)
        if value >= 100.0 or changed_mode or now - self._last_time >= self._MIN_INTERVAL:
            if value != self._last_value:
                self._last_time = now
                self._last_value = value
                self._signals.progress.emit(value)


TaskFn = Callable[[SignalReporter, CancelToken], Any]


class Task(QRunnable):
    def __init__(self, fn: TaskFn) -> None:
        super().__init__()
        self.setAutoDelete(False)  # vòng đời do JobQueue quản lý
        self.fn = fn
        self.signals = TaskSignals()
        self.cancel_token = CancelToken()

    def run(self) -> None:
        reporter = SignalReporter(self.signals)
        try:
            result = self.fn(reporter, self.cancel_token)
        except Cancelled:
            self.signals.cancelled.emit()
        except UserError as exc:
            log.warning("%s | chi tiết: %s", exc, exc.detail)
            self.signals.failed.emit(str(exc), exc.detail, exc.code)
        except Exception as exc:
            log.error("Lỗi không mong muốn:\n%s", traceback.format_exc())
            self.signals.failed.emit("Lỗi không mong muốn.", traceback.format_exc()[-2000:], "")
        else:
            self.signals.finished.emit(result)
