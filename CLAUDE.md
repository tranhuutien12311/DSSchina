# DSSchina — Phần mềm tải video Douyin/TikTok + xuất SRT đa ngôn ngữ

> File này là bản giao việc cho Claude Code. Đọc hết trước khi làm.

## Quy tắc làm việc (bắt buộc)
1. Phần mềm dùng **cá nhân**, không phát hành.
2. **Chưa code khi chưa được người dùng duyệt.** Trước mỗi phần lớn, trình bày ngắn cách làm và chờ chữ "duyệt".
3. Chỗ nào chưa rõ thì **hỏi lại**, không tự đoán.
4. Giao tiếp và giao diện bằng **tiếng Việt**.
5. Làm từng phần, xong phần nào gửi người dùng chạy thử phần đó.
6. **Không bao giờ ghi API key vào mã nguồn** hay file cấu hình đi kèm code. Key do người dùng nhập trong màn Cài đặt, lưu cục bộ (ví dụ `%APPDATA%/DSSchina/settings.json`), thêm vào `.gitignore`.

## Mục tiêu
App desktop Windows, **trọng tâm là xuất SRT** (mỗi ngôn ngữ một file riêng). Người dùng thường tải video bằng Cốc Cốc rồi đưa file vào app.
3 kiểu đầu vào: **dán link** (yt-dlp tải, giữ lại file MP4) · **cookies.txt** cho Douyin (chọn ngay trên màn chính) · **chọn / kéo thả một hoặc nhiều file** video (xử lý lần lượt).

### SRT phải đạt 3 yêu cầu (người dùng nhấn mạnh)
- **Chính xác**: large-v3 (mặc định, đổi được sang large-v3-turbo trong Cài đặt), beam 5, temperature 0, khoá ngôn ngữ cả video, lọc câu bịa + câu Whisper tự chấm "không có tiếng nói", phồn thể → giản thể (OpenCC).
- **Đầy đủ**: sau lượt chính, Silero VAD dò đoạn có tiếng người chưa có phụ đề → nhận dạng lại riêng đoạn đó (lọc chặt hơn); báo **độ phủ** tính trên file SRT cuối, < 90% thì cảnh báo.
- **Rõ ràng**: ≤ 18 chữ Trung / 42 chữ Latin mỗi dòng, ≤ 6 giây, ngắt ở dấu câu / chỗ ngừng nói, ≥ 1 giây và đủ tốc độ đọc (9 chữ Trung/giây), không chồng nhau, cách nhau 80 ms, dòng nháy (< 0,5 giây) gộp vào dòng sau; tiếng Trung bỏ ，。 giữ ？！ (tắt được). Tự kiểm tra sau khi xuất + bảng "Xem phụ đề".
- Bài học thực nghiệm (đừng làm lại): `vad_filter=True` và `initial_prompt` làm mất câu / in lại câu gợi ý → KHÔNG dùng; VAD chỉ dùng để kiểm tra độ phủ.
Yêu cầu: giao diện dễ dùng, clean code, xử lý nhanh, dễ cập nhật và bảo trì lâu dài.

## Môi trường máy người dùng (đã kiểm tra)
- Windows 11 (10.0.26100), ổ C trống ~175 GB
- GPU **NVIDIA RTX 3060 12 GB** (driver 610.88) → chạy được Whisper large-v3
- Python 3.13.17 (đã có trên PATH, có `py`), Node.js v26, VS Code
- Môi trường ảo của dự án: `.venv` → chạy app: `.venv\Scripts\python.exe -m app`
- Có git 2.56.1
- **Chưa có ffmpeg** → app tự tải ffmpeg portable (bản yt-dlp/FFmpeg-Builds) vào `%LOCALAPPDATA%\DSSchina\bin`
- Người dùng đăng nhập Douyin bằng **Edge**
- Thư mục dự án: `C:\Users\Administrator\Desktop\DSSchina`

## Công nghệ đã chốt
| Phần | Chọn |
|---|---|
| Ngôn ngữ / UI | Python + **PySide6** (Qt), giao diện tiếng Việt, sáng/tối |
| Tải video | **yt-dlp** (Douyin + TikTok), có nút "Cập nhật bộ tải" trong app. Ô chọn chất lượng: Cao nhất (mặc định) / 1080p / 720p / 540p — không có đúng mức thì lấy mức gần nhất thấp hơn. Douyin cần cookie đọc từ **Edge** (phải đóng Edge nếu bị khoá file); dự phòng chọn file `cookies.txt` trong Cài đặt. Dự phòng xa hơn: bộ parse Douyin riêng nếu yt-dlp hỏng |
| Âm thanh | **ffmpeg**: xuất MP3, tách audio 16 kHz mono cho nhận dạng giọng |
| Giọng nói → chữ | **faster-whisper** chạy GPU, tự chọn model theo VRAM (máy này: large-v3) |
| Chữ trên hình → chữ | **PaddleOCR** GPU, lấy mẫu vùng phụ đề ~2–3 khung/giây, gộp khung giống nhau liên tiếp để ra mốc thời gian |
| Dịch | Kiểu plugin, thứ tự: **Gemini API gói miễn phí** (mặc định) → **Google Dịch miễn phí** (deep-translator) khi chưa có key hoặc hết lượt. Để sẵn OpenAI và Claude trong Cài đặt |
| Hàng đợi | QThreadPool chạy nền, UI không bị treo; thiết kế sẵn để sau thêm nhiều link |
| Đóng gói | PyInstaller → `.exe`; model AI tải về ở lần chạy đầu |

## Chế độ SRT
- **Tự động** (mặc định): ưu tiên giọng nói; nếu video ít lời thoại thì chuyển sang OCR chữ trên hình
- **Giọng nói**
- **Chữ trên hình**

## Dịch theo ngữ cảnh
- Gửi cho AI: tiêu đề video + các dòng phụ đề **đánh số** → AI trả đúng số dòng, giữ nguyên mốc thời gian.
- Video dài: chia lô, các lô gối nhau vài dòng để giữ ngữ cảnh.
- Có bảng thuật ngữ (glossary) cho tên riêng để dịch nhất quán.
- ~34 ngôn ngữ đích, lấy theo danh sách ngôn ngữ phổ biến (trùng danh sách ElevenLabs hỗ trợ) (mã BCP-47: `vi`, `zh-TW`, `fil`…); chọn bằng hộp thoại có tìm kiếm, ngôn ngữ hay dùng ghim đầu.
- Mỗi dòng gửi AI kèm `[max N chars]` tính theo thời gian hiện (17 ký tự/giây, chữ CJK 9/giây); câu lệnh dặn dịch câu cảm thán tự nhiên, 块/元 = tệ/yuan, xưng hô theo quan hệ nhân vật và nhất quán.
- Bộ dịch dự phòng hỏng giữa chừng → ghi rõ "dòng X–Y dịch bằng Google Dịch". Câu dịch quá dài so với thời gian hiện → báo trong nhật ký.
- **Dịch đúng nhân vật** (đã duyệt 2026-11-23): trước khi dịch, 1 lượt AI `analyze_cast` (Gemini nghe kèm âm thanh mono 16 kHz 32 kbps, ≤ 15 MB; tắt được trong Cài đặt) → nhân vật (tên Hán Việt, giới tính, vai vế), quan hệ từng cặp, mỗi dòng ai nói → nói với ai. Lưu `ten.nhan-vat.json` cạnh SRT, dịch lại từ .srt thì dùng lại. Khi dịch mỗi dòng gửi kèm `[C2→C1]` + mô tả nhân vật; AI trả bảng xưng hô (gọi/tự xưng) từng cặp, cặp nào chốt ở lô đầu thì giữ cho cả phim (riêng từng ngôn ngữ). SRT xuất ra KHÔNG ghi tên nhân vật; bảng "Xem phụ đề" có cột Nhân vật. Chạy thật: 6 nhân vật, 61/61 dòng, xưng hô chị/em – ta/tụi mày nhất quán.
- Gemini: hạn mức miễn phí tính **theo ngày, riêng từng model**; model mới nhất hay quá tải (503) hoặc treo. Model nào quá tải/treo/hết lượt ngày → đổi ngay model Flash kế tiếp (`rank_models`, tối đa 6) và nhớ trong lần mở app (quá tải: bỏ qua 10 phút, hết lượt: 6 giờ). Chỉ khi mọi model hết lượt mới tắt AI và dùng Google Dịch. Mỗi lô dịch ~20 giây (model có "suy nghĩ"; hạ thinkingLevel không nhanh hơn ổn định → giữ mặc định).
- Google Dịch miễn phí dùng cổng `translate.googleapis.com` (client=gtx); cổng web cũ của deep-translator bị chặn 429 → chỉ làm dự phòng cuối.
- Gemini free: người dùng tự tạo key ở Google AI Studio (không cần thẻ). Có giới hạn lượt/phút và lượt/ngày → xử lý lỗi hết lượt bằng cách tự chuyển sang Google Dịch và báo trên UI.

## Đầu ra
- Mọi kết quả (file trên máy lẫn link) lưu vào thư mục ô **"Lưu vào"** (mặc định `Downloads\DSSchina`), **mỗi video một thư mục con** đặt theo tên video (≤ 50 ký tự). Không lưu cạnh file gốc nữa (người dùng đổi ý 2026-11-23).
- `tieu-de.mp4`, `tieu-de.mp3`
- `tieu-de.zh.srt`, `tieu-de.vi.srt`, `tieu-de.en.srt`, … (mỗi ngôn ngữ một file)
- Tên file được làm sạch ký tự không hợp lệ trên Windows.

## Cấu trúc thư mục
```
app/
  ui/          giao diện, không chứa logic
  core/        hàng đợi tác vụ, điều phối luồng
  services/    downloader, audio, transcriber, speech_coverage, subtitle_format, ocr, translator, srt_writer
  config/      cài đặt người dùng (JSON, lưu ngoài mã nguồn)
tests/
```
Nguyên tắc: UI chỉ gọi `core`; `core` gọi `services`; mỗi service có interface rõ ràng để dễ thay thế (ví dụ đổi bộ dịch, đổi bộ tải).

## Luồng hoạt động
1. Dán link → nhận diện nền tảng (Douyin / TikTok)
2. Tick chọn: MP4 / MP3 / SRT (+ chọn chế độ SRT và các ngôn ngữ cần dịch)
3. Tải video (yt-dlp) → nếu cần MP3: ffmpeg chuyển đổi
4. Nếu cần SRT: tách audio → Whisper (và/hoặc OCR) → SRT gốc
5. Dịch sang từng ngôn ngữ đã chọn → mỗi ngôn ngữ ghi một file SRT
6. Hiện tiến độ từng bước, nút mở thư mục kết quả

## Thứ tự làm (giao từng phần cho người dùng thử)
1. Khung app + nhập link / cookies.txt / file + SRT từ **giọng nói** đạt 3 yêu cầu chất lượng — ĐÃ LÀM (nhánh `feat/srt-chat-luong`)
2. **Dịch** nhiều ngôn ngữ (Gemini → Google Dịch) + bảng xem trước "Gốc | Dịch" — ĐÃ LÀM; chưa chạy thật với Gemini (người dùng chưa có key)
2b. ~~Nhân vật + file ElevenLabs~~ — BỎ (2026-11-23): người dùng chỉ cần SRT gốc + SRT dịch; lồng tiếng làm bằng phần mềm khác. Không làm CSV ElevenLabs, Demucs, gọi API lồng tiếng.
3. Phụ đề từ **chữ trên hình** (OCR) + chế độ Tự động
4. Đóng gói **.exe**

## Để sau
- Dán nhiều **link** một lần (nhiều **file** đã làm được)
