import json

from app.config.settings import Settings, SettingsStore


def test_roundtrip(tmp_path):
    store = SettingsStore(tmp_path / "sub" / "settings.json")
    s = Settings(output_dir="D:/out", theme="dark", quality="720", want_srt=True)
    store.save(s)
    loaded = store.load()
    assert loaded == s


def test_missing_file_gives_defaults(tmp_path):
    s = SettingsStore(tmp_path / "none.json").load()
    assert s.quality == "best" and s.cookie_source == "edge" and s.output_dir


def test_invalid_values_and_unknown_keys(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"theme": "pink", "quality": "4k", "future_key": 1}), encoding="utf-8")
    s = SettingsStore(path).load()
    assert s.theme == "light" and s.quality == "best"


def test_translation_defaults_and_key_hidden(tmp_path):
    s = Settings(gemini_key="SECRET-123", translate_to=["vi", "xx", "en"], translator="bogus")
    assert s.translate_to == ["vi", "en"] and s.translator == "gemini"
    assert "SECRET" not in repr(s)
    assert s.api_key("gemini") == "SECRET-123" and s.api_key("google") == ""
    assert Settings().translate_to == ["vi"]


def test_corrupt_file_gives_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert SettingsStore(path).load() == Settings()
