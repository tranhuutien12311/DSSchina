from pathlib import Path

from app.services.downloader import (
    CookieConfig, DownloadRequest, build_options, explain_error, format_sort_for,
)
from app.services.platform import Platform


def _req(platform=Platform.DOUYIN, quality="best", cookies=CookieConfig()):
    return DownloadRequest("https://x", platform, Path("C:/tmp"), quality, cookies)


def test_format_sort():
    assert format_sort_for("best")[0] == "res"
    assert format_sort_for("720")[0] == "res:720"
    assert "vcodec:h264" in format_sort_for("1080")


def test_douyin_reads_edge_cookies():
    opts = build_options(_req(), Path("C:/ff"))
    assert opts["cookiesfrombrowser"] == ("edge", None, None, None)
    assert opts["ffmpeg_location"] == str(Path("C:/ff"))
    assert opts["merge_output_format"] == "mp4"


def test_douyin_cookie_file():
    opts = build_options(_req(cookies=CookieConfig("file", "C:/c.txt")), None)
    assert opts["cookiefile"] == "C:/c.txt"
    assert "cookiesfrombrowser" not in opts and "ffmpeg_location" not in opts


def test_tiktok_never_uses_cookies():
    opts = build_options(_req(platform=Platform.TIKTOK), None)
    assert "cookiesfrombrowser" not in opts and "cookiefile" not in opts


def test_explain_edge_locked():
    msg = explain_error("ERROR: Could not copy Chrome cookie database", _req())
    assert "đóng hết cửa sổ Edge" in msg


def test_explain_fresh_cookies():
    msg = explain_error("[Douyin] 123: Fresh cookies (not necessarily logged in) are needed", _req())
    assert "cookie mới" in msg


def test_explain_unknown_suggests_update():
    msg = explain_error("something odd", _req(platform=Platform.TIKTOK))
    assert "Cập nhật bộ tải" in msg
