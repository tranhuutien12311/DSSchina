"""Các thư mục dữ liệu của app — luôn nằm ngoài mã nguồn."""

from __future__ import annotations

import os
from pathlib import Path

from app import APP_NAME


def _env_dir(var: str, fallback: Path) -> Path:
    value = os.environ.get(var)
    return Path(value) if value else fallback


def config_dir() -> Path:
    """%APPDATA%\\DSSchina — nơi lưu settings.json (có thể chứa API key)."""
    return _env_dir("APPDATA", Path.home() / "AppData" / "Roaming") / APP_NAME


def data_dir() -> Path:
    """%LOCALAPPDATA%\\DSSchina — công cụ và model tải về (dung lượng lớn)."""
    return _env_dir("LOCALAPPDATA", Path.home() / "AppData" / "Local") / APP_NAME


def bin_dir() -> Path:
    return data_dir() / "bin"


def models_dir() -> Path:
    return data_dir() / "models"


def default_output_dir() -> Path:
    return Path.home() / "Downloads" / APP_NAME
