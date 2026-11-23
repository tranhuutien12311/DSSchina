from pathlib import Path

from app.services.media_file import as_local_media, is_audio_only, is_subtitle, subtitle_title_and_lang


def test_subtitle_detection_and_language_suffix(tmp_path):
    f = tmp_path / "Mèo lạc.zh.srt"
    f.write_text("x", encoding="utf-8")
    assert as_local_media(str(f)) == f.resolve() and is_subtitle(f)
    assert subtitle_title_and_lang(Path("Mèo lạc.zh.srt")) == ("Mèo lạc", "zh")
    assert subtitle_title_and_lang(Path("Mèo lạc.zh-CN.srt")) == ("Mèo lạc", "zh")
    assert subtitle_title_and_lang(Path("Mèo lạc.srt")) == ("Mèo lạc", "auto")
    assert subtitle_title_and_lang(Path("Tập 1.2.srt")) == ("Tập 1.2", "auto")


def test_existing_video(tmp_path):
    f = tmp_path / "clip.MP4"
    f.write_bytes(b"x")
    assert as_local_media(str(f)) == f.resolve()
    assert as_local_media(f'"{f}"') == f.resolve()  # "Copy as path" của Windows có ngoặc kép


def test_file_url_from_drag_drop(tmp_path):
    f = tmp_path / "ếch cua.mp4"
    f.write_bytes(b"x")
    url = "file:///" + str(f).replace("\\", "/").replace(" ", "%20")
    assert as_local_media(url) == f.resolve()


def test_rejects_missing_wrong_type_and_links(tmp_path):
    (tmp_path / "note.txt").write_text("x")
    assert as_local_media(str(tmp_path / "missing.mp4")) is None
    assert as_local_media(str(tmp_path / "note.txt")) is None
    assert as_local_media("https://v.douyin.com/abc/") is None
    assert as_local_media("") is None


def test_audio_only(tmp_path):
    assert is_audio_only(tmp_path / "a.m4a")
    assert not is_audio_only(tmp_path / "a.mp4")


def test_controller_reads_many_quoted_paths(tmp_path):
    from app.core.controller import AppController
    a, b = tmp_path / "a b.mp4", tmp_path / "c.mp4"
    a.write_bytes(b"x")
    b.write_bytes(b"x")
    text = AppController.join_paths([str(a), str(b)])
    sources = AppController.analyze_sources(text)
    assert [s.local_file for s in sources] == [a.resolve(), b.resolve()]
    assert AppController.analyze_sources(AppController.join_paths([str(a)]))[0].local_file == a.resolve()
    assert not AppController.analyze_sources(f'"{a}" "https://v.douyin.com/x/"')[0].is_valid
