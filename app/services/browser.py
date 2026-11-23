"""Đóng Microsoft Edge (kể cả tiến trình chạy ngầm) để mở khoá file cookie."""

from __future__ import annotations

import subprocess
import time

from app.services.common import CancelToken, UserError

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_EDGE_EXE = "msedge.exe"


def edge_process_count() -> int:
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {_EDGE_EXE}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, timeout=15, creationflags=_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    return sum(1 for line in out.splitlines() if _EDGE_EXE.lower() in line.lower())


def close_edge(cancel: CancelToken | None = None, timeout_s: float = 15.0) -> None:
    """Đóng Edge: trước hết yêu cầu đóng bình thường, sau đó buộc đóng phần còn chạy ngầm."""
    cancel = cancel or CancelToken()
    if edge_process_count() == 0:
        return
    _taskkill(force=False)
    if _wait_until_closed(3.0, cancel):
        return
    _taskkill(force=True)
    if not _wait_until_closed(timeout_s, cancel):
        raise UserError("Không đóng được Edge. Hãy tự đóng Edge (hoặc khởi động lại máy) rồi thử lại.")


def _taskkill(force: bool) -> None:
    cmd = ["taskkill", "/IM", _EDGE_EXE, "/T"] + (["/F"] if force else [])
    subprocess.run(cmd, capture_output=True, timeout=30, creationflags=_NO_WINDOW)


def _wait_until_closed(seconds: float, cancel: CancelToken) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        cancel.check()
        if edge_process_count() == 0:
            time.sleep(0.5)  # chờ Windows nhả hẳn khoá file
            return True
        time.sleep(0.5)
    return edge_process_count() == 0
