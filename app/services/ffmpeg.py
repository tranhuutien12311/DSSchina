"""Tìm hoặc tự tải ffmpeg portable vào %LOCALAPPDATA%\\DSSchina\\bin."""

from __future__ import annotations

import shutil
import urllib.request
import zipfile
from pathlib import Path

from app.services.common import CancelToken, ProgressFn, UserError, no_progress

# Bản build ffmpeg do nhóm yt-dlp duy trì (đã vá lỗi riêng cho yt-dlp)
FFMPEG_ZIP_URL = (
    "https://github.com/yt-dlp/FFmpeg-Builds/releases/download/latest/"
    "ffmpeg-master-latest-win64-gpl.zip"
)
_EXES = ("ffmpeg.exe", "ffprobe.exe")
_CHUNK = 1024 * 256


class FfmpegManager:
    def __init__(self, bin_dir: Path) -> None:
        self.bin_dir = bin_dir

    def find(self) -> Path | None:
        """Thư mục chứa ffmpeg.exe + ffprobe.exe, ưu tiên bản của app."""
        if all((self.bin_dir / exe).is_file() for exe in _EXES):
            return self.bin_dir
        on_path = shutil.which("ffmpeg")
        if on_path:
            folder = Path(on_path).parent
            if (folder / "ffprobe.exe").is_file():
                return folder
        return None

    def require(self) -> Path:
        folder = self.find()
        if folder is None:
            raise UserError("Chưa có ffmpeg. Hãy bấm “Tải ffmpeg” khi app hỏi, hoặc khởi động lại app.")
        return folder

    def ffmpeg(self) -> Path:
        return self.require() / "ffmpeg.exe"

    def ffprobe(self) -> Path:
        return self.require() / "ffprobe.exe"

    def install(self, on_progress: ProgressFn = no_progress, cancel: CancelToken | None = None) -> Path:
        cancel = cancel or CancelToken()
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        zip_path = self.bin_dir / "ffmpeg-download.zip"
        try:
            self._download(zip_path, on_progress, cancel)
            self._extract(zip_path)
        finally:
            zip_path.unlink(missing_ok=True)
        folder = self.find()
        if folder is None:
            raise UserError("Tải ffmpeg xong nhưng không tìm thấy ffmpeg.exe trong gói.")
        return folder

    @staticmethod
    def _download(dest: Path, on_progress: ProgressFn, cancel: CancelToken) -> None:
        request = urllib.request.Request(FFMPEG_ZIP_URL, headers={"User-Agent": "DSSchina"})
        try:
            with urllib.request.urlopen(request, timeout=30) as resp, dest.open("wb") as out:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                while chunk := resp.read(_CHUNK):
                    cancel.check()
                    out.write(chunk)
                    done += len(chunk)
                    on_progress(done * 100 / total if total else None)
        except OSError as exc:
            raise UserError(f"Không tải được ffmpeg — kiểm tra kết nối mạng.\nChi tiết: {exc}") from exc

    def _extract(self, zip_path: Path) -> None:
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.namelist():
                name = member.rsplit("/", 1)[-1]
                if name in _EXES and "/bin/" in member:
                    with zf.open(member) as src, (self.bin_dir / name).open("wb") as dst:
                        shutil.copyfileobj(src, dst)
