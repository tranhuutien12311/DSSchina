from pathlib import Path

from app.services.common import ERR_EDGE_DECRYPT, ERR_EDGE_LOCKED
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
    err = explain_error("ERROR: Could not copy Chrome cookie database", _req())
    assert err.code == ERR_EDGE_LOCKED
    assert "Edge đang chạy" in str(err)
    assert "Could not copy" in err.detail


def test_edge_lock_code_only_when_using_edge():
    err = explain_error("ERROR: Could not copy Chrome cookie database",
                        _req(cookies=CookieConfig("file", "C:/c.txt")))
    assert err.code != ERR_EDGE_LOCKED


def test_explain_edge_decrypt():
    assert explain_error("Failed to decrypt with DPAPI", _req()).code == ERR_EDGE_DECRYPT


def test_explain_fresh_cookies():
    err = explain_error("[Douyin] 123: Fresh cookies (not necessarily logged in) are needed", _req())
    assert "cookie chưa đủ mới" in str(err)


def test_explain_unknown_suggests_update_and_keeps_detail():
    err = explain_error("something odd", _req(platform=Platform.TIKTOK))
    assert "Cập nhật bộ tải" in str(err)
    assert err.detail == "something odd" and err.code == ""
