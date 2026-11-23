"""Tải video Douyin / TikTok bằng yt-dlp."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from app.services.common import (
    ERR_EDGE_DECRYPT, ERR_EDGE_LOCKED, CancelToken, Cancelled, ProgressFn, StatusFn, UserError,
    no_progress, no_status,
)
from app.services.ffmpeg import FfmpegManager
from app.services.platform import Platform

QUALITY_LABELS = {
    "best": "Cao nhất",
    "1080": "1080p",
    "720": "720p",
    "540": "540p",
}


@dataclass(frozen=True)
class CookieConfig:
    source: str = "edge"  # "edge" | "file" | "none"
    file: str = ""


@dataclass(frozen=True)
class DownloadRequest:
    url: str
    platform: Platform
    dest_dir: Path
    quality: str = "best"
    cookies: CookieConfig = CookieConfig()


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    title: str
    video_id: str
    width: int | None = None
    height: int | None = None

    @property
    def resolution_label(self) -> str:
        if self.width and self.height:
            return f"{self.width}x{self.height} ({min(self.width, self.height)}p)"
        return "không rõ độ phân giải"


class Downloader(Protocol):
    def download(self, request: DownloadRequest, on_progress: ProgressFn = no_progress,
                 on_status: StatusFn = no_status, cancel: CancelToken | None = None) -> DownloadResult: ...

    def version(self) -> str: ...


def format_sort_for(quality: str) -> list[str]:
    """Thứ tự ưu tiên định dạng cho yt-dlp.

    "res" trong yt-dlp là cạnh NGẮN của khung hình, nên video dọc 1080x1920 vẫn
    tính là 1080p. "res:720" = lấy bản lớn nhất nhưng không quá 720p; nếu video
    không có bản nào ≤ 720p thì lấy bản nhỏ nhất. Cùng độ phân giải thì ưu tiên
    H.264 để mở được trên mọi trình phát Windows.
    """
    res = "res" if quality == "best" else f"res:{int(quality)}"
    return [res, "vcodec:h264", "acodec:aac"]


def build_options(request: DownloadRequest, ffmpeg_dir: Path | None) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "format": "bv*+ba/b",
        "format_sort": format_sort_for(request.quality),
        "merge_output_format": "mp4",
        "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
        "paths": {"home": str(request.dest_dir), "temp": str(request.dest_dir)},
        "outtmpl": "%(id)s.%(ext)s",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": False,
        "noprogress": True,
        "concurrent_fragment_downloads": 4,
        "retries": 5,
        "socket_timeout": 30,
    }
    if ffmpeg_dir is not None:
        opts["ffmpeg_location"] = str(ffmpeg_dir)
    # Chỉ Douyin cần cookie; TikTok để trống cho nhanh và tránh lỗi khoá file của Edge
    if request.platform is Platform.DOUYIN:
        if request.cookies.source == "edge":
            opts["cookiesfrombrowser"] = ("edge", None, None, None)
        elif request.cookies.source == "file" and request.cookies.file:
            opts["cookiefile"] = request.cookies.file
    return opts


def explain_error(message: str, request: DownloadRequest) -> UserError:
    """Đổi lỗi kỹ thuật của yt-dlp thành lỗi có lời giải thích tiếng Việt."""
    low = message.lower()
    using_edge = request.platform is Platform.DOUYIN and request.cookies.source == "edge"

    def err(text: str, code: str = "") -> UserError:
        return UserError(text, detail=message, code=code)

    if using_edge and ("could not copy" in low or "permission denied" in low or "database is locked" in low):
        return err("Không đọc được cookie của Edge vì Edge đang chạy và khoá file cookie.\n"
                   "Edge vẫn có thể chạy ngầm dù bạn đã tắt hết cửa sổ.", ERR_EDGE_LOCKED)
    if using_edge and ("dpapi" in low or "decrypt" in low or "app-bound" in low or "app bound" in low):
        return err("Không giải mã được cookie của Edge (Edge bản mới mã hoá cookie).\n"
                   "Hãy vào Cài đặt → chọn “File cookies.txt” và xuất cookie douyin.com bằng extension.",
                   ERR_EDGE_DECRYPT)
    if "fresh cookies" in low or ("cookie" in low and request.platform is Platform.DOUYIN):
        return err("Douyin từ chối vì cookie chưa đủ mới.\n"
                   "Mở douyin.com trên Edge (đăng nhập càng tốt), xem 1 video, đóng Edge rồi bấm Tải lại.\n"
                   "Nếu vẫn lỗi: bấm “Cập nhật bộ tải”, hoặc dùng file cookies.txt trong Cài đặt.")
    if "unsupported url" in low:
        return err("Link này không được hỗ trợ. Hãy dán link video Douyin hoặc TikTok.")
    if any(k in low for k in ("404", "not available", "unavailable", "private", "removed", "deleted")):
        return err("Video không tồn tại, đã bị xoá hoặc đang để riêng tư.")
    if any(k in low for k in ("timed out", "connection", "network", "getaddrinfo", "ssl")):
        return err("Lỗi mạng khi tải video. Kiểm tra kết nối rồi thử lại.")
    return err("Không tải được video.\nThử bấm “Cập nhật bộ tải” rồi tải lại.")


class _YtdlpLogger:
    def __init__(self, on_status: StatusFn) -> None:
        self._on_status = on_status

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        self._on_status(f"Cảnh báo bộ tải: {msg}")

    def error(self, msg: str) -> None:
        pass  # lỗi được bắt và giải thích ở download()


class YtDlpDownloader:
    def __init__(self, ffmpeg: FfmpegManager) -> None:
        self._ffmpeg = ffmpeg

    def version(self) -> str:
        from yt_dlp.version import __version__
        return __version__

    def download(self, request: DownloadRequest, on_progress: ProgressFn = no_progress,
                 on_status: StatusFn = no_status, cancel: CancelToken | None = None) -> DownloadResult:
        import yt_dlp

        cancel = cancel or CancelToken()
        opts = build_options(request, self._ffmpeg.find())
        opts["logger"] = _YtdlpLogger(on_status)

        def progress_hook(d: dict[str, Any]) -> None:
            cancel.check()
            if d.get("status") == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                done = d.get("downloaded_bytes") or 0
                on_progress(done * 100 / total if total else None)
            elif d.get("status") == "finished":
                on_progress(100.0)

        def postprocessor_hook(d: dict[str, Any]) -> None:
            cancel.check()
            if d.get("status") == "started" and d.get("postprocessor") in ("Merger", "VideoRemuxer"):
                on_status("Đang ghép hình và tiếng…")
                on_progress(None)

        opts["progress_hooks"] = [progress_hook]
        opts["postprocessor_hooks"] = [postprocessor_hook]

        if "cookiesfrombrowser" in opts:
            on_status("Đọc cookie Douyin từ Edge…")
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(request.url, download=True)
        except Cancelled:
            raise
        except Exception as exc:  # yt-dlp và bộ đọc cookie ném nhiều loại lỗi khác nhau
            if cancel.cancelled:
                raise Cancelled() from exc
            raise explain_error(str(exc), request) from exc

        if info is None:
            raise UserError("Bộ tải không trả về thông tin video.")
        if info.get("_type") == "playlist" and info.get("entries"):
            info = next(e for e in info["entries"] if e)
        return DownloadResult(
            path=self._downloaded_path(info, request.dest_dir),
            title=info.get("title") or info.get("description") or info.get("id") or "video",
            video_id=str(info.get("id") or "video"),
            width=info.get("width"),
            height=info.get("height"),
        )

    @staticmethod
    def _downloaded_path(info: dict[str, Any], dest_dir: Path) -> Path:
        for item in info.get("requested_downloads") or []:
            path = item.get("filepath")
            if path and Path(path).is_file():
                return Path(path)
        video_id = str(info.get("id"))
        matches = sorted(dest_dir.glob(f"{video_id}.*"), key=lambda p: p.stat().st_size, reverse=True)
        if not matches:
            raise UserError("Tải xong nhưng không tìm thấy file video.")
        return matches[0]
