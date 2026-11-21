"""Phát hiện GPU NVIDIA và nạp thư viện CUDA (cài qua pip) cho CTranslate2."""

from __future__ import annotations

import os
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_dll_handles: list[object] = []  # giữ tham chiếu, nếu bị thu gom thì Windows gỡ thư mục DLL


@lru_cache(maxsize=1)
def register_nvidia_dlls() -> list[str]:
    """Thêm các thư mục nvidia/*/bin (cuBLAS, cuDNN) vào đường dẫn tìm DLL.

    Phải gọi TRƯỚC khi import faster_whisper / ctranslate2.
    """
    if sys.platform != "win32":
        return []
    try:
        import nvidia  # gói namespace do nvidia-cublas-cu12 / nvidia-cudnn-cu12 tạo ra
    except ImportError:
        return []
    added: list[str] = []
    for base in list(getattr(nvidia, "__path__", [])):
        for bin_dir in sorted(Path(base).glob("*/bin")):
            if bin_dir.is_dir():
                _dll_handles.append(os.add_dll_directory(str(bin_dir)))
                added.append(str(bin_dir))
    if added:
        os.environ["PATH"] = os.pathsep.join(added + [os.environ.get("PATH", "")])
    return added


@lru_cache(maxsize=1)
def nvidia_vram_mb() -> int | None:
    """Dung lượng VRAM của GPU lớn nhất (MB), None nếu không có nvidia-smi."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=10, creationflags=_NO_WINDOW, check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    values = [int(v) for v in out.split() if v.strip().isdigit()]
    return max(values) if values else None


def cuda_device_count() -> int:
    register_nvidia_dlls()
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count()
    except Exception:
        return 0
