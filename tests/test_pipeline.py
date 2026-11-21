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

    def transcribe(self, wav, language, on_progress, on_status, cancel):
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


def test_douyin_hints_chinese_tiktok_autodetects(tmp_path):
    tr = FakeTranscriber()
    run_job(_opts(tmp_path, want_mp4=False, want_srt=True), _services(transcriber=tr), Rep(), CancelToken())
    run_job(_opts(tmp_path, want_mp4=False, want_srt=True, platform=Platform.TIKTOK),
            _services(transcriber=tr), Rep(), CancelToken())
    assert tr.languages == ["zh", None]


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


def test_nothing_selected_is_rejected(tmp_path):
    with pytest.raises(UserError):
        run_job(_opts(tmp_path, want_mp4=False), _services(), Rep(), CancelToken())
