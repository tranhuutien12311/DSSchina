"""Điểm khởi động app: python -m app"""

from __future__ import annotations

import logging
import os
import sys

from app import APP_NAME, paths


def _ensure_std_streams() -> None:
    """Chạy bằng pythonw.exe (không có console) thì sys.stdout/stderr là None.

    Thư viện nào in ra màn hình (thanh tiến độ tải model…) sẽ lỗi
    "'NoneType' object has no attribute 'write'" → trỏ chúng vào devnull.
    """
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def _setup_logging() -> None:
    log_dir = paths.data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_dir / "dsschina.log", encoding="utf-8"),
                  logging.StreamHandler(sys.stderr)],
    )
    # Bớt log mỗi request HTTP của thư viện tải model
    for noisy in ("httpx", "httpx2", "huggingface_hub"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def main() -> int:
    _ensure_std_streams()
    # App tự hiện tiến độ tải model — tắt thanh tiến độ dạng chữ của huggingface_hub
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    _setup_logging()
    # Nạp DLL CUDA sớm, trước khi bất kỳ thư viện AI nào được import
    from app.services.gpu import register_nvidia_dlls
    register_nvidia_dlls()

    from PySide6.QtWidgets import QApplication

    from app.core.controller import AppController
    from app.ui.main_window import MainWindow
    from app.ui.theme import apply_theme

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    controller = AppController()
    apply_theme(app, controller.settings.theme)
    window = MainWindow(controller)
    window.show()
    return app.exec()
