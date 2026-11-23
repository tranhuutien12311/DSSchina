"""Kiểm tra luồng điều phối bằng các service giả (không cần mạng, ffmpeg hay GPU)."""

from pathlib import Path

import pytest

from app.core.job import JobOptions
from app.core.pipeline import Services, run_job
from app.services.common import CancelToken, Cancelled, UserError
from app.services.downloader import DownloadResult
from app.services.platform import Platform
from app.services.srt_writer import Segment
from app.services.transcriber import Transcript


class FakeFfmpeg:
    def require(self):
        return Path(".")


class FakeDownloader:
    def __init__(self, title="Video thử #tag"):
        self.title = title
        self.requests = []

    def download(self, request, on_progress, on_status, cancel):
        self.requests.append(request)
        path = request.dest_dir / "123.mp4"
        path.write_bytes(b"video")
        on_progress(100.0)
        return DownloadResult(path, self.title, "123", 1080, 1920)

    def version(self):
        return "test"


class FakeAudio:
    def __init__(self, has_audio=True):
        self._has_audio = has_audio

    def has_audio(self, media):
        return self._has_audio

    def to_mp3(self, src, dst, bitrate, on_progress, cancel):
        dst.write_bytes(b"mp3")
        return dst

    def extract_wav16k(self, src, dst, on_progress, cancel):
        dst.write_bytes(b"wav")
        return dst


class FakeTranscriber:
    def __init__(self, segments=None, cancel_inside=False):
        self.segments = [Segment(0, 1, "你好")] if segments is None else segments
        self.cancel_inside = cancel_inside
        self.languages = []

    def transcribe(self, wav, language, model="large-v3", on_progress=None, on_status=None, cancel=None):
        self.models = getattr(self, "models", []) + [model]
        self.languages.append(language)
        if self.cancel_inside:
            cancel.cancel()
            cancel.check()
        return Transcript("zh", list(self.segments))


class Rep:
    def __init__(self):
        self.steps, self.logs = [], []

    def step(self, t):
        self.steps.append(t)

    def progress(self, p):
        pass

    def log(self, t):
        self.logs.append(t)


def _services(**kw):
    return Services(ffmpeg=FakeFfmpeg(), downloader=kw.get("downloader", FakeDownloader()),
                    audio=kw.get("audio", FakeAudio()), transcriber=kw.get("transcriber", FakeTranscriber()))


def _opts(tmp_path, **kw):
    return JobOptions(url="https://v.douyin.com/x/", platform=kw.pop("platform", Platform.DOUYIN),
                      output_dir=tmp_path, **kw)


def _visible(tmp_path):
    return sorted(p.name for p in tmp_path.iterdir())


def test_all_outputs_named_from_title(tmp_path):
    result = run_job(_opts(tmp_path, want_mp4=True, want_mp3=True, want_srt=True), _services(), Rep(), CancelToken())
    assert _visible(tmp_path) == ["Video thử.mp3", "Video thử.mp4", "Video thử.zh.srt"]
    assert len(result.files) == 3
    assert "你好" in (tmp_path / "Video thử.zh.srt").read_text(encoding="utf-8-sig")


def test_mp3_only_does_not_keep_video(tmp_path):
    run_job(_opts(tmp_path, want_mp4=False, want_mp3=True), _services(), Rep(), CancelToken())
    assert _visible(tmp_path) == ["Video thử.mp3"]


def test_existing_file_not_overwritten(tmp_path):
    (tmp_path / "Video thử.mp4").write_bytes(b"old")
    run_job(_opts(tmp_path), _services(), Rep(), CancelToken())
    assert (tmp_path / "Video thử.mp4").read_bytes() == b"old"
    assert (tmp_path / "Video thử (2).mp4").exists()


def test_language_always_autodetected(tmp_path):
    # Video Douyin thoại tiếng Anh: ép "zh" từng làm Whisper bịa chữ → luôn tự nhận diện
    tr = FakeTranscriber()
    run_job(_opts(tmp_path, want_mp4=False, want_srt=True), _services(transcriber=tr), Rep(), CancelToken())
    run_job(_opts(tmp_path, want_mp4=False, want_srt=True, platform=Platform.TIKTOK),
            _services(transcriber=tr), Rep(), CancelToken())
    assert tr.languages == [None, None]


def test_no_speech_adds_note_and_no_srt(tmp_path):
    result = run_job(_opts(tmp_path, want_srt=True), _services(transcriber=FakeTranscriber(segments=[])),
                     Rep(), CancelToken())
    assert _visible(tmp_path) == ["Video thử.mp4"]
    assert result.notes


def test_video_without_audio_track(tmp_path):
    result = run_job(_opts(tmp_path, want_srt=True), _services(audio=FakeAudio(has_audio=False)),
                     Rep(), CancelToken())
    assert "không có tiếng" in result.notes[0]


def test_cancel_leaves_no_files(tmp_path):
    with pytest.raises(Cancelled):
        run_job(_opts(tmp_path, want_mp3=True, want_srt=True),
                _services(transcriber=FakeTranscriber(cancel_inside=True)), Rep(), CancelToken())
    assert _visible(tmp_path) == []


def test_local_file_keeps_original_and_uses_its_name(tmp_path):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    original = src_dir / "Ếch và cua #douyin.mp4"
    original.write_bytes(b"video")
    out = tmp_path / "out"
    downloader = FakeDownloader()
    tr = FakeTranscriber()
    result = run_job(JobOptions(output_dir=out, local_file=original, want_mp4=False, want_mp3=True, want_srt=True),
                     _services(downloader=downloader, transcriber=tr), Rep(), CancelToken())
    assert original.read_bytes() == b"video"           # file gốc còn nguyên
    assert downloader.requests == []                    # không tải gì
    assert _visible(out) == ["Ếch và cua.mp3", "Ếch và cua.zh.srt"]
    assert tr.languages == [None]                       # file lạ → tự nhận diện ngôn ngữ
    assert len(result.files) == 2


def test_local_file_requires_mp3_or_srt(tmp_path):
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    with pytest.raises(UserError):
        run_job(JobOptions(output_dir=tmp_path, local_file=f, want_mp4=True), _services(), Rep(), CancelToken())


class FakeEngine:
    primary_name = "Gemini"

    def __init__(self, fail_lang=None):
        self.calls = []
        self.fail_lang = fail_lang

    def translate(self, segments, title, source_lang, target_lang, on_progress, on_status, cancel):
        from app.services.translator.base import TranslatorError
        from app.services.translator.engine import TranslationOutcome
        self.calls.append((title, source_lang, target_lang))
        if target_lang == self.fail_lang:
            raise TranslatorError("hỏng")
        return TranslationOutcome([Segment(s.start, s.end, f"{target_lang}:{s.text}") for s in segments],
                                  used={"Gemini"}, notes=["ghi chú"])


def _with_engine(engine, **kw):
    svc = _services(**kw)
    svc.translation_factory = lambda config, on_status, cancel: engine
    return svc


def test_translation_writes_one_file_per_language_and_skips_source(tmp_path):
    eng = FakeEngine()
    res = run_job(_opts(tmp_path, want_mp4=False, want_srt=True, translate_to=("vi", "zh", "en")),
                  _with_engine(eng), Rep(), CancelToken())
    assert _visible(tmp_path) == ["Video thử.en.srt", "Video thử.vi.srt", "Video thử.zh.srt"]
    assert [c[2] for c in eng.calls] == ["vi", "en"]            # bỏ "zh" vì gốc đã là tiếng Trung
    assert eng.calls[0][:2] == ("Video thử #tag", "zh")          # gửi tiêu đề gốc làm ngữ cảnh
    assert "vi:你好" in (tmp_path / "Video thử.vi.srt").read_text(encoding="utf-8-sig")
    assert "ghi chú" in res.notes


def test_translation_error_for_one_language_keeps_others(tmp_path):
    res = run_job(_opts(tmp_path, want_mp4=False, want_srt=True, translate_to=("vi", "en")),
                  _with_engine(FakeEngine(fail_lang="vi")), Rep(), CancelToken())
    assert _visible(tmp_path) == ["Video thử.en.srt", "Video thử.zh.srt"]
    assert any("Không dịch được" in n for n in res.notes)


def test_srt_file_only_translates(tmp_path):
    src = tmp_path / "in" / "Mèo lạc.zh.srt"
    src.parent.mkdir()
    src.write_text("1\n00:00:01,000 --> 00:00:02,000\n悬赏我\n", encoding="utf-8")
    out = tmp_path / "out"
    eng = FakeEngine()
    run_job(JobOptions(output_dir=out, local_file=src, want_mp4=False, translate_to=("vi",)),
            _with_engine(eng, transcriber=FakeTranscriber(segments=[])), Rep(), CancelToken())
    assert _visible(out) == ["Mèo lạc.vi.srt"]
    assert eng.calls == [("Mèo lạc", "zh", "vi")]
    assert src.exists()


def test_srt_file_requires_target_language(tmp_path):
    src = tmp_path / "a.srt"
    src.write_text("1\n00:00:01,000 --> 00:00:02,000\nx\n", encoding="utf-8")
    with pytest.raises(UserError):
        run_job(JobOptions(output_dir=tmp_path, local_file=src), _services(), Rep(), CancelToken())


def test_nothing_selected_is_rejected(tmp_path):
    with pytest.raises(UserError):
        run_job(_opts(tmp_path, want_mp4=False), _services(), Rep(), CancelToken())


def test_srt_is_finalized_and_listed_for_preview(tmp_path):
    tr = FakeTranscriber(segments=[Segment(0, 0.3, "你好，世界。"), Segment(0.35, 0.6, "你好，世界。"),
                                   Segment(3, 4, "真的吗？")])
    eng = FakeEngine()
    res = run_job(_opts(tmp_path, want_mp4=False, want_srt=True, translate_to=("vi",)),
                  _with_engine(eng, transcriber=tr), Rep(), CancelToken())
    text = (tmp_path / "Video thử.zh.srt").read_text(encoding="utf-8-sig")
    assert "你好 世界" in text and "，" not in text      # kiểu phụ đề Trung
    assert "真的吗？" in text                            # giữ dấu hỏi
    assert text.count("你好") == 1                       # gộp dòng lặp liền nhau
    assert "00:00:00,000 --> 00:00:01,000" in text      # kéo đủ 1 giây để kịp đọc
    vi = (tmp_path / "Video thử.vi.srt").read_text(encoding="utf-8-sig")
    assert "vi:你好，世界。" in vi                        # bản đi dịch giữ dấu câu
    assert [p.name for p in res.subtitles] == ["Video thử.zh.srt", "Video thử.vi.srt"]
    assert tr.models == ["large-v3"]


def test_zh_style_can_be_turned_off_and_model_passed(tmp_path):
    tr = FakeTranscriber(segments=[Segment(0, 2, "你好，世界。")])
    run_job(_opts(tmp_path, want_mp4=False, want_srt=True, zh_style=False, whisper_model="large-v3-turbo"),
            _services(transcriber=tr), Rep(), CancelToken())
    assert "你好，世界。" in (tmp_path / "Video thử.zh.srt").read_text(encoding="utf-8-sig")
    assert tr.models == ["large-v3-turbo"]


def test_low_coverage_adds_note(tmp_path):
    class LowCoverage(FakeTranscriber):
        def transcribe(self, *a, **kw):
            t = super().transcribe(*a, **kw)
            t.speech = [(0.0, 1.0), (10.0, 10.8)]   # 0,8 / 1,8 giây chưa có phụ đề
            return t
    res = run_job(_opts(tmp_path, want_mp4=False, want_srt=True), _services(transcriber=LowCoverage()),
                  Rep(), CancelToken())
    assert any("56%" in n for n in res.notes)


def test_folder_per_video_for_local_file(tmp_path):
    src = tmp_path / "src" / "Ếch và cua #douyin.mp4"
    src.parent.mkdir()
    src.write_bytes(b"video")
    out = tmp_path / "DSSchina"
    res = run_job(JobOptions(output_dir=out, local_file=src, want_mp4=False, want_mp3=True, want_srt=True,
                             folder_per_video=True), _services(), Rep(), CancelToken())
    assert _visible(out) == ["Ếch và cua"]                       # một thư mục con, không file lẻ
    assert _visible(out / "Ếch và cua") == ["Ếch và cua.mp3", "Ếch và cua.zh.srt"]
    assert res.output_dir == out / "Ếch và cua"
    assert _visible(src.parent) == ["Ếch và cua #douyin.mp4"]     # không ghi gì cạnh file gốc


def test_folder_per_video_for_link_uses_downloaded_title(tmp_path):
    res = run_job(_opts(tmp_path, want_mp4=True, want_srt=True, folder_per_video=True), _services(), Rep(),
                  CancelToken())
    assert _visible(tmp_path) == ["Video thử"]
    assert _visible(tmp_path / "Video thử") == ["Video thử.mp4", "Video thử.zh.srt"]
    # chạy lại cùng video → vào lại thư mục đó, file mới không đè file cũ
    run_job(_opts(tmp_path, want_mp4=True, folder_per_video=True), _services(), Rep(), CancelToken())
    assert "Video thử (2).mp4" in _visible(tmp_path / "Video thử")
    assert res.subtitles == [tmp_path / "Video thử" / "Video thử.zh.srt"]
