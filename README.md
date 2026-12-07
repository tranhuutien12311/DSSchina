# DSSchina

**Ứng dụng desktop Windows tạo phụ đề SRT đa ngôn ngữ cho video Douyin / TikTok**:
nhận dạng giọng nói bằng Whisper chạy GPU, sau đó dịch theo ngữ cảnh bằng AI (Gemini),
có tính đến nhân vật và cách xưng hô.

> Dự án cá nhân · Python 3.13 · PySide6 · faster-whisper (CUDA) · Gemini API · 148 test tự động

---

## Bài toán

Video ngắn tiếng Trung (phim ngắn, vlog) thường không có phụ đề, hoặc phụ đề bị "đốt" vào hình.
Muốn xem hoặc lồng tiếng sang tiếng Việt / tiếng Anh thì cần:

1. lấy được video (từ link hoặc file đã tải),
2. ra phụ đề gốc **chính xác, đầy đủ, dễ đọc**,
3. dịch sang nhiều ngôn ngữ mà **giữ nguyên mốc thời gian** và **xưng hô đúng quan hệ nhân vật**
   (chị/em, ta/ngươi…). Đây là chỗ máy dịch thường làm sai.

DSSchina gom cả ba bước vào một giao diện tiếng Việt: kéo thả file hoặc dán link, chọn ngôn ngữ,
và nhận về mỗi ngôn ngữ một file `.srt`.

## Tính năng chính

| Nhóm | Chi tiết |
|---|---|
| **Đầu vào** | Dán link Douyin/TikTok (tải bằng yt-dlp, đọc cookie từ Edge hoặc `cookies.txt`) · chọn hoặc kéo thả **nhiều file** video, xử lý lần lượt trong hàng đợi |
| **Nhận dạng giọng nói** | faster-whisper `large-v3` trên GPU (đổi được sang `large-v3-turbo`), tự chọn model theo VRAM, tự lùi về CPU nếu không có GPU |
| **Độ đầy đủ** | Silero VAD dò những đoạn có tiếng người mà chưa có phụ đề, rồi nhận dạng lại riêng các đoạn đó. Báo **độ phủ** tính trên file SRT cuối cùng, cảnh báo khi dưới 90% |
| **Dễ đọc** | Mỗi dòng ≤ 18 chữ Trung / 42 chữ Latin và ≤ 6 giây · ngắt ở dấu câu hoặc chỗ ngừng nói · đủ thời gian đọc (9 chữ Trung/giây) · không chồng nhau · tự gộp dòng hiện quá nhanh · đổi phồn thể sang giản thể (OpenCC) |
| **Dịch theo ngữ cảnh** | Gửi AI tiêu đề và các dòng **đánh số**, AI trả đúng số dòng. Video dài thì chia lô, các lô gối nhau vài dòng để giữ ngữ cảnh. Có bảng thuật ngữ cho tên riêng và giới hạn độ dài mỗi câu dịch theo thời gian hiện |
| **Dịch đúng nhân vật** | Trước khi dịch, Gemini **nghe kèm âm thanh** để xác định nhân vật, giới tính, vai vế, quan hệ và từng dòng là ai nói với ai. Bảng xưng hô được chốt một lần và giữ nhất quán cả phim |
| **~34 ngôn ngữ đích** | Mã BCP-47 (`vi`, `en`, `zh-TW`, `fil`…), hộp chọn có tìm kiếm, ghim ngôn ngữ hay dùng |
| **Chịu lỗi** | Model Gemini quá tải (503) hoặc hết lượt thì tự chuyển sang model Flash kế tiếp. Khi mọi model đều hết lượt thì chuyển sang Google Dịch miễn phí, và nhật ký ghi rõ dòng X–Y được dịch bằng Google Dịch |
| **Xem lại** | Bảng "Xem phụ đề" hiện các cột Gốc / Dịch / Nhân vật, kèm tự kiểm tra chất lượng sau khi xuất |
| **Đầu ra** | Mỗi video một thư mục: `ten.mp4`, `ten.mp3`, `ten.zh.srt`, `ten.vi.srt`, `ten.en.srt`… |

## Kiến trúc

```mermaid
flowchart LR
    UI["app/ui<br/>PySide6, tiếng Việt<br/>sáng/tối"] --> Core["app/core<br/>controller · hàng đợi QThreadPool<br/>pipeline các bước"]
    Core --> DL["downloader<br/>yt-dlp + cookie"]
    Core --> AU["audio / ffmpeg<br/>16 kHz mono, MP3"]
    Core --> TR["transcriber<br/>faster-whisper GPU"]
    Core --> COV["speech_coverage<br/>Silero VAD"]
    Core --> FMT["subtitle_format<br/>ngắt dòng, căn thời gian"]
    Core --> TL["translator<br/>Gemini · OpenAI · Claude<br/>Google Dịch dự phòng"]
    Core --> SRT["srt_writer"]
```

- **Phân lớp nghiêm ngặt**: `ui` chỉ gọi `core`, `core` gọi `services`. Giao diện không chứa logic nghiệp vụ.
- **Bộ dịch dạng plugin**: mọi bộ dịch cùng một interface (`translator/base.py`). Engine lo việc chia lô,
  kiểm tra số dòng trả về và chuyển sang bộ dự phòng. Muốn thêm nhà cung cấp mới chỉ cần viết thêm một file.
- **Chạy nền**: tải, nhận dạng và dịch chạy trên `QThreadPool`, nên giao diện không bị treo và có tiến độ từng bước.
- **Không lộ khoá**: API key do người dùng nhập trong màn Cài đặt, lưu ở `%APPDATA%\DSSchina\settings.json`
  (nằm ngoài repo, đã chặn bằng `.gitignore`). `repr()` của cấu hình được che khoá, có test kiểm tra.
- **Tự cài phụ thuộc nặng**: ffmpeg portable và model Whisper được tải về `%LOCALAPPDATA%\DSSchina` ở lần chạy đầu.
  Trong app có nút "Cập nhật bộ tải" để cập nhật yt-dlp.

## Quyết định kỹ thuật dựa trên đo đạc

Các tham số dưới đây được chọn sau khi chạy thử trên video thật, không lấy theo mặc định:

- **`temperature=0`, `beam_size=5`, `condition_on_previous_text=False`**: nhận đủ 16/16 câu, chạy hai lần ra kết quả
  giống hệt nhau. Để temperature dự phòng (lấy mẫu ngẫu nhiên) thì mỗi lần chạy ra một kết quả khác.
  Bỏ điều kiện theo câu trước để tránh Whisper lặp một câu vô hạn.
- **Không dùng `vad_filter` và `initial_prompt` khi nhận dạng**: cả hai đều làm mất câu hoặc chèn lại câu gợi ý
  vào phụ đề. VAD chỉ được dùng ở bước *kiểm tra độ phủ*.
- **Lọc câu bịa theo nhiều chỉ số**: câu thật nói chồng lên nhạc có `no_speech_prob` khoảng 0,7 nhưng `avg_logprob`
  khoảng −0,4. Vì vậy không loại câu chỉ vì `no_speech` cao mà kết hợp thêm `avg_logprob` và `compression_ratio`.
  Các đoạn nhận dạng lại thì áp ngưỡng chặt hơn.
- **Hạn mức Gemini tính riêng theo từng model**: hệ thống xếp hạng các model Flash, nhớ model nào đang quá tải
  (bỏ qua 10 phút) hoặc hết lượt (bỏ qua 6 giờ), nhờ vậy lượt miễn phí không bị phí vào các model đang lỗi.

## Công nghệ

Python 3.13 · PySide6 (Qt 6) · faster-whisper / CTranslate2 (CUDA 12) · Silero VAD · OpenCC · yt-dlp · ffmpeg ·
Gemini API (gói miễn phí), OpenAI, Claude (tuỳ chọn) · pytest

## Chạy thử

Yêu cầu: Windows 10/11, Python 3.13. Nên có GPU NVIDIA (máy phát triển dùng RTX 3060 12 GB); không có GPU thì app chạy bằng CPU nhưng chậm hơn.

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.venv\Scripts\python.exe -m app
```

Hoặc bấm đúp `chay-app.bat`. Để dịch bằng Gemini, tạo key miễn phí ở Google AI Studio rồi nhập trong **Cài đặt**.
Chưa có key thì app vẫn dịch được bằng Google Dịch.

### Test

```powershell
.venv\Scripts\python.exe -m pytest -q
```

148 test chạy không cần mạng và GPU. Chúng bao phủ: ngắt dòng và căn thời gian phụ đề, lọc câu bịa, tính độ phủ,
phân tích nhân vật, chia lô và chuyển bộ dịch dự phòng, nhận diện link, làm sạch tên file, và pipeline đầu-cuối với các service giả lập.

## Cấu trúc thư mục

```
app/
  ui/          giao diện: cửa sổ chính, cài đặt, chọn ngôn ngữ, xem phụ đề
  core/        controller, hàng đợi tác vụ, pipeline
  services/    downloader, audio, ffmpeg, transcriber, speech_coverage,
               subtitle_format, srt_writer, translator/ (gemini, openai, claude, google_free, cast)
  config/      cài đặt người dùng (JSON, lưu ngoài mã nguồn)
tests/         148 test
```

## Lộ trình

- [x] Khung app, tải MP4/MP3, phụ đề SRT từ giọng nói đạt 3 tiêu chí chất lượng
- [x] Dịch đa ngôn ngữ theo ngữ cảnh, xoay vòng model Gemini, dự phòng Google Dịch
- [x] Dịch đúng nhân vật và xưng hô
- [ ] Phụ đề từ chữ trên hình (PaddleOCR) và chế độ Tự động chọn giọng nói hoặc OCR
- [ ] Đóng gói `.exe` bằng PyInstaller
- [ ] Dán nhiều link một lần

## Lưu ý

Phần mềm viết cho mục đích cá nhân và học tập. Người dùng tự chịu trách nhiệm tuân thủ điều khoản của nền tảng
và bản quyền nội dung video.
