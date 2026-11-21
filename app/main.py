"""Điểm khởi động app: python -m app"""

from __future__ import annotations

import logging
import sys

from app import APP_NAME, paths


def _setup_logging() -> None:
    log_dir = paths.data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_dir / "dsschina.log", encoding="utf-8"),
                  logging.StreamHandler(sys.stderr)],
    )


def main() -> int:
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
