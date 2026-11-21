from app.services.filename import sanitize_filename, unique_base


def test_removes_windows_invalid_chars():
    assert sanitize_filename('a<b>c:d"e/f\\g|h?i*j') == "a b c d e f g h i j"


def test_drops_hashtags_but_keeps_text():
    assert sanitize_filename("今天去爬山 #旅行 #vlog") == "今天去爬山"


def test_only_hashtags_keeps_words():
    assert sanitize_filename("#旅行 #vlog") == "旅行 vlog"


def test_trailing_dots_and_spaces_removed():
    assert sanitize_filename("hello...  ") == "hello"


def test_reserved_names_prefixed():
    assert sanitize_filename("CON") == "_CON"
    assert sanitize_filename("com1.txt") == "_com1.txt"


def test_length_limited():
    assert len(sanitize_filename("x" * 300)) == 80


def test_empty_title_falls_back():
    assert sanitize_filename("   ") == "video"
    assert sanitize_filename("???") == "video"


def test_vietnamese_kept():
    assert sanitize_filename("Món ngon Hà Nội") == "Món ngon Hà Nội"


def test_unique_base_adds_counter(tmp_path):
    (tmp_path / "clip.mp4").write_text("x")
    assert unique_base(tmp_path, "clip", [".mp4", ".mp3"]) == "clip (2)"
    (tmp_path / "clip (2).mp3").write_text("x")
    assert unique_base(tmp_path, "clip", [".mp4", ".mp3"]) == "clip (3)"
    assert unique_base(tmp_path, "other", [".mp4"]) == "other"
