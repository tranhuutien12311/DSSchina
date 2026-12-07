"""Điều phối các bước của một tác vụ: tải → MP3 → phụ đề → dịch → đưa file ra thư mục kết quả.

Không phụ thuộc Qt để dễ test. Mọi file được tạo trong một thư mục tạm cạnh thư
mục kết quả, chỉ chuyển ra ngoài khi tất cả các bước thành công — huỷ giữa chừng
hay gặp lỗi đều không để lại file dở dang.
"""

from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Protocol, Sequence

from app.core.job import JobOptions, JobResult
from app.services.audio import AudioService
from app.services.common import CancelToken, StatusFn, UserError
from app.services.downloader import QUALITY_LABELS, Downloader, DownloadRequest
from app.services.ffmpeg import FfmpegManager
from app.services.filename import sanitize_filename, unique_base
from app.services.media_file import is_subtitle, subtitle_title_and_lang
from app.services.speech_coverage import coverage
from app.services.srt_writer import Segment, parse_srt, write_srt
from app.services.subtitle_format import check_quality, finalize, zh_subtitle_style
from app.services.transcriber import Transcriber
from app.services.translator import TranslationConfig, build_engine, languages
from app.services.translator.base import TranslatorError
from app.services.translator.cast import CAST_SUFFIX, Cast, cast_path_for, load_cast
from app.services.translator.engine import TranslationEngine


FOLDER_NAME_LENGTH = 50


class Reporter(Protocol):
    def step(self, text: str) -> None: ...
    def progress(self, percent: float | None) -> None: ...
    def log(self, text: str) -> None: ...


TranslationFactory = Callable[[TranslationConfig, StatusFn, CancelToken], TranslationEngine]


@dataclass
class Services:
    ffmpeg: FfmpegManager
    downloader: Downloader
    audio: AudioService
    transcriber: Transcriber
    translation_factory: TranslationFactory = field(default=build_engine)


def run_job(options: JobOptions, services: Services, reporter: Reporter, cancel: CancelToken) -> JobResult:
    problem = options.validate()
    if problem:
        raise UserError(problem)
    if not options.is_subtitle_only:
        services.ffmpeg.require()
    output_dir = options.output_dir
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise UserError(f"Không tạo được thư mục lưu: {output_dir}\nChi tiết: {exc}") from exc

    work = Path(tempfile.mkdtemp(prefix=".dsschina-", dir=output_dir))
    try:
        return _run(options, services, reporter, cancel, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _run(options: JobOptions, services: Services, reporter: Reporter, cancel: CancelToken,
         work: Path) -> JobResult:
    result = JobResult(output_dir=options.output_dir)
    staged: list[tuple[Path, str]] = []  # (file trong thư mục tạm, đuôi file đích)
    subtitles: list[Segment] = []
    source_lang = "auto"
    media: Path | None = None  # video/âm thanh gốc (để AI nghe giọng nhân vật); None khi chỉ có .srt

    if options.local_file is not None and is_subtitle(options.local_file):
        # 0. File phụ đề có sẵn → chỉ dịch
        title, source_lang = subtitle_title_and_lang(options.local_file)
        try:
            subtitles = parse_srt(options.local_file.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError as exc:
            raise UserError(f"Không đọc được file phụ đề.\nChi tiết: {exc}") from exc
        if not subtitles:
            raise UserError("File .srt không có dòng phụ đề nào đọc được.")
        reporter.log(f"Đọc được {len(subtitles)} dòng từ {options.local_file.name} (ngôn ngữ gốc: {source_lang}).")
    else:
        # 1. Lấy video: tải từ link, hoặc dùng file có sẵn (không bao giờ di chuyển/xoá file gốc)
        if options.local_file is not None:
            media = options.local_file
            title = media.stem
            reporter.log(f"Dùng file có sẵn: {media}")
        else:
            assert options.platform is not None
            reporter.step(f"Đang tải video {options.platform.value} ({QUALITY_LABELS[options.quality]})")
            download = services.downloader.download(
                DownloadRequest(options.url, options.platform, work, options.quality, options.cookies),
                on_progress=reporter.progress, on_status=reporter.log, cancel=cancel,
            )
            reporter.log(f"Đã tải: “{download.title[:100]}” — {download.resolution_label}")
            media, title = download.path, download.title
            if options.want_mp4:
                staged.append((media, ".mp4"))

        # 2. MP3
        if options.want_mp3:
            cancel.check()
            reporter.step("Đang tạo MP3")
            mp3 = services.audio.to_mp3(media, work / "audio.mp3", options.mp3_bitrate_kbps,
                                        on_progress=reporter.progress, cancel=cancel)
            staged.append((mp3, ".mp3"))

        # 3. Phụ đề từ giọng nói
        if options.want_srt:
            subtitles, source_lang = _transcribe(options, media, services, reporter, cancel, work, staged, result)

    # 4. Dịch sang từng ngôn ngữ đã chọn — mỗi ngôn ngữ một file
    if subtitles and options.translate_to:
        _translate_all(options, services, reporter, cancel, work, staged, result,
                       subtitles, source_lang, title, media)

    # 5. Đưa file ra thư mục kết quả với tên sạch, không đè file cũ
    cancel.check()
    if not staged:
        raise UserError("Không tạo được file nào.\n" + "\n".join(result.notes))
    reporter.step("Đang lưu file")
    reporter.progress(None)
    dest = options.output_dir
    if options.folder_per_video:
        # Mỗi video một thư mục; tên ngắn hơn tên file để đường dẫn không vượt giới hạn Windows
        dest = dest / sanitize_filename(title, max_length=FOLDER_NAME_LENGTH)
        try:
            dest.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise UserError(f"Không tạo được thư mục: {dest}\nChi tiết: {exc}") from exc
    result.output_dir = dest
    base = unique_base(dest, sanitize_filename(title), [s for _, s in staged])
    for src, suffix in staged:
        dst = dest / f"{base}{suffix}"
        shutil.move(str(src), dst)
        result.files.append(dst)
        if suffix.endswith(".srt"):
            result.subtitles.append(dst)
    reporter.progress(100.0)
    return result


def _transcribe(options: JobOptions, media: Path, services: Services, reporter: Reporter, cancel: CancelToken, work: Path,
                staged: list[tuple[Path, str]], result: JobResult) -> tuple[list[Segment], str]:
    cancel.check()
    if not services.audio.has_audio(media):
        result.notes.append("Video không có tiếng nên không tạo được phụ đề giọng nói.")
        return [], "auto"
    reporter.step("Đang tách âm thanh cho nhận dạng giọng nói")
    wav = services.audio.extract_wav16k(media, work / "speech.wav", on_progress=reporter.progress, cancel=cancel)
    reporter.step("Đang nhận dạng giọng nói (Whisper)")
    # Không ép ngôn ngữ: video Douyin vẫn có thể thoại tiếng Anh; ép "zh" làm Whisper bịa chữ
    transcript = services.transcriber.transcribe(
        wav, language=None, model=options.whisper_model,
        on_progress=reporter.progress, on_status=reporter.log, cancel=cancel,
    )
    if not transcript.segments:
        result.notes.append("Không nghe thấy lời thoại nào trong video "
                            "(chế độ chữ trên hình sẽ có ở phần sau).")
        return [], transcript.language
    # Bản giữ dấu câu đi dịch (AI hiểu ngữ cảnh tốt hơn); bản ghi file theo kiểu phụ đề đã chọn
    segments = finalize(transcript.segments, transcript.language, zh_style=False)
    shown = segments
    if options.zh_style and transcript.language == "zh":
        shown = [Segment(x.start, x.end, t) for x in segments if (t := zh_subtitle_style(x.text))]
    srt = write_srt(shown, work / "subtitle.srt")
    staged.append((srt, f".{transcript.language}.srt"))
    reporter.log(f"Nhận dạng được {len(segments)} dòng phụ đề (ngôn ngữ: {transcript.language}).")
    # Độ phủ tính trên đúng file sẽ lưu
    _report_quality(coverage(transcript.speech, shown), shown, reporter, result)
    return segments, transcript.language


COVERAGE_WARN = 0.9


def _report_quality(cov: float | None, segments: Sequence[Segment], reporter: Reporter,
                    result: JobResult) -> None:
    """Báo độ phủ (ĐẦY ĐỦ) và các dòng khó đọc (RÕ RÀNG) cho người dùng."""
    if cov is not None:
        reporter.log(f"Độ phủ: {cov:.0%} thời lượng có tiếng người đã có phụ đề.")
        if cov < COVERAGE_WARN:
            result.notes.append(
                f"Phụ đề mới phủ {cov:.0%} đoạn có tiếng người — phần còn thiếu thường là tiếng hát, "
                "tiếng hét hoặc nói chồng lên nhạc. Nên xem lại file phụ đề.")
    warnings = check_quality(segments)
    for w in warnings[:10]:
        reporter.log(f"  Kiểm tra: {w}")
    if warnings:
        result.notes.append(f"Tự kiểm tra thấy {len(warnings)} dòng cần xem lại (chi tiết trong nhật ký).")
    else:
        reporter.log("Tự kiểm tra: không có dòng chồng thời gian, trống hay hiện quá nhanh.")


MAX_CAST_AUDIO_BYTES = 15_000_000  # Gemini nhận tối đa ~20 MB mỗi yêu cầu (âm thanh gửi kèm)


def _get_cast(options: JobOptions, services: Services, engine: TranslationEngine, reporter: Reporter,
              cancel: CancelToken, work: Path, staged: list[tuple[Path, str]], subtitles: Sequence[Segment],
              title: str, media: Path | None) -> Cast | None:
    """Nhân vật + ai nói câu nào: dùng lại file .nhan-vat.json nếu có, không thì nhờ AI phân tích."""
    if options.local_file is not None and is_subtitle(options.local_file):
        saved = load_cast(cast_path_for(options.local_file))
        if saved is not None and saved.matches(subtitles):
            reporter.log(f"Dùng lại phân tích nhân vật đã lưu: {_cast_summary(saved)}")
            return saved
    if not engine.can_analyze_cast:
        reporter.log("Bộ dịch hiện tại không phân tích được nhân vật (cần Gemini/OpenAI/Claude có key) "
                     "— dịch theo ngữ cảnh, không có thông tin ai nói.")
        return None
    cancel.check()
    reporter.step("Đang phân tích nhân vật (ai nói, nói với ai)")
    reporter.progress(None)
    audio: bytes | None = None
    if media is not None and options.cast_audio:
        try:
            clip = services.audio.to_speech_mp3(media, work / "cast.mp3", cancel=cancel)
            data = clip.read_bytes()
            if len(data) <= MAX_CAST_AUDIO_BYTES:
                audio = data
            else:
                reporter.log("Video quá dài để gửi âm thanh — phân tích nhân vật chỉ dựa trên lời thoại.")
        except UserError as exc:
            reporter.log(f"Không tách được âm thanh cho AI ({exc}) — phân tích dựa trên lời thoại.")
    cast = engine.analyze_cast(title, subtitles, audio, on_status=reporter.log)
    if cast is None:
        return None
    path = work / "cast.json"
    path.write_text(cast.to_json(), encoding="utf-8")
    staged.append((path, CAST_SUFFIX))
    reporter.log(f"Nhân vật{' (có nghe giọng)' if cast.used_audio else ''}: {_cast_summary(cast)}")
    return cast


def _cast_summary(cast: Cast) -> str:
    names = ", ".join(f"{c.name_vi or c.name} ({c.id})" for c in cast.characters)
    known = sum(1 for line in cast.lines if line.speaker in cast.by_id())
    return f"{names} — xác định được người nói {known}/{len(cast.lines)} dòng."


def _translate_all(options: JobOptions, services: Services, reporter: Reporter, cancel: CancelToken,
                   work: Path, staged: list[tuple[Path, str]], result: JobResult,
                   subtitles: Sequence[Segment], source_lang: str, title: str,
                   media: Path | None = None) -> None:
    targets = []
    for code in options.translate_to:
        if languages.same_language(source_lang, code):
            reporter.log(f"Bỏ qua dịch sang {code}: phụ đề gốc đã là ngôn ngữ này.")
        else:
            targets.append(code)
    if not targets:
        return
    engine = services.translation_factory(options.translation, reporter.log, cancel)
    cast = _get_cast(options, services, engine, reporter, cancel, work, staged, subtitles, title, media)
    for code in targets:
        cancel.check()
        label = languages.get(code).label if languages.get(code) else code
        reporter.step(f"Đang dịch sang {label} ({engine.primary_name})")
        reporter.progress(0)
        try:
            outcome = engine.translate(subtitles, title, source_lang, code, on_progress=reporter.progress,
                                       on_status=reporter.log, cancel=cancel, cast=cast)
        except TranslatorError as exc:
            result.notes.append(f"Không dịch được sang {label}: {exc}")
            reporter.log(f"Lỗi dịch sang {label}: {exc} {exc.detail}".strip())
            continue
        path = write_srt(outcome.segments, work / f"subtitle.{code}.srt")
        staged.append((path, f".{code}.srt"))
        for note in outcome.notes:
            if note not in result.notes:
                result.notes.append(note)
        reporter.log(f"Đã dịch {len(outcome.segments)} dòng sang {label} bằng {', '.join(sorted(outcome.used))}.")
        # Câu dịch dài hơn thời gian hiện → khó đọc kịp / khó lồng tiếng kịp
        warnings = [w for w in check_quality(outcome.segments) if "quá" in w]
        if warnings:
            reporter.log(f"  {label}: {len(warnings)} dòng dịch hơi dài so với thời gian hiện "
                         f"— ví dụ {warnings[0].rstrip('.')}")
