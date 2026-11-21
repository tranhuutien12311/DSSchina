# DSSchina

Tải video Douyin / TikTok → MP4, MP3 và phụ đề SRT từ giọng nói (Whisper chạy GPU). Dùng cá nhân.

## Chạy app
- Bấm đúp `chay-app.bat`, hoặc: `.venv\Scripts\python.exe -m app`

## Cài lại môi trường (máy mới)
```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

## Chạy test
```powershell
.venv\Scripts\python.exe -m pytest -q
```

## Dữ liệu ngoài mã nguồn
- Cài đặt: `%APPDATA%\DSSchina\settings.json`
- ffmpeg, model Whisper, nhật ký lỗi: `%LOCALAPPDATA%\DSSchina\` (`bin\`, `models\`, `logs\`)

## Cấu trúc
- `app/ui` — giao diện (chỉ gọi `core`)
- `app/core` — controller, hàng đợi QThreadPool, pipeline các bước
- `app/services` — downloader (yt-dlp), ffmpeg, audio, transcriber (faster-whisper), srt_writer, platform, filename, updater
- `app/config` — cài đặt người dùng
- `tests/` — test không cần mạng/GPU
