import pytest

from app.services.platform import Platform, detect_platform, extract_url


@pytest.mark.parametrize("url, expected", [
    ("https://v.douyin.com/iABCdef/", Platform.DOUYIN),
    ("https://www.douyin.com/video/7300000000000000000", Platform.DOUYIN),
    ("https://www.iesdouyin.com/share/video/123/", Platform.DOUYIN),
    ("https://www.tiktok.com/@user/video/7300000000000000000", Platform.TIKTOK),
    ("https://vm.tiktok.com/ZMabc123/", Platform.TIKTOK),
    ("https://vt.tiktok.com/ZSabc123/", Platform.TIKTOK),
    ("https://www.youtube.com/watch?v=x", None),
    ("https://notdouyin.com/x", None),
])
def test_detect_platform(url, expected):
    assert detect_platform(url) is expected


def test_extract_from_douyin_share_text():
    text = "7.89 复制打开抖音，看看【某某的作品】今天去爬山 # 旅行 https://v.douyin.com/iABCdef/ abc:/ x@y.com 01/01"
    assert extract_url(text) == "https://v.douyin.com/iABCdef/"


def test_extract_without_scheme():
    assert extract_url("v.douyin.com/iABCdef/") == "https://v.douyin.com/iABCdef/"


def test_extract_nothing():
    assert extract_url("không có link") is None
