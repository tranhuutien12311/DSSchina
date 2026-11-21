"""Cập nhật yt-dlp lên bản mới nhất (Douyin/TikTok đổi cách chặn thường xuyên)."""

from __future__ import annotations

import subprocess
import sys

from app.services.common import UserError

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def installed_ytdlp_version() -> str:
    """Đọc phiên bản trên đĩa (không phải bản đã nạp trong bộ nhớ)."""
    out = subprocess.run([sys.executable, "-c", "import yt_dlp.version as v; print(v.__version__)"],
                         capture_output=True, text=True, timeout=60, creationflags=_NO_WINDOW)
    return out.stdout.strip() or "không rõ"


def update_ytdlp() -> tuple[str, str]:
    """Trả về (bản cũ, bản mới)."""
    if getattr(sys, "frozen", False):
        raise UserError("Bản .exe sẽ có cách cập nhật riêng (làm ở phần đóng gói).")
    before = installed_ytdlp_version()
    proc = subprocess.run([sys.executable, "-m", "pip", "install", "--upgrade", "--quiet", "yt-dlp"],
                          capture_output=True, text=True, timeout=600, creationflags=_NO_WINDOW)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()[-800:]
        raise UserError(f"Cập nhật bộ tải thất bại — kiểm tra mạng.\nChi tiết: {detail}")
    return before, installed_ytdlp_version()
