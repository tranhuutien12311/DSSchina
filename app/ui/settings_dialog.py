"""Màn Cài đặt: phụ đề (model Whisper, kiểu dấu câu), dịch, cookie Douyin, chất lượng MP3."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
    QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QRadioButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from app import paths
from app.config.settings import Settings
from app.core.controller import AppController
from app.core.job import PROVIDERS

_BITRATES = (128, 192, 256, 320)
_WHISPER_MODELS = {
    "large-v3": "large-v3 — chính xác nhất (mặc định)",
    "large-v3-turbo": "large-v3-turbo — nhanh gấp ~3 lần, tiếng Trung kém hơn một chút",
}
_KEY_PROVIDERS = ("gemini", "openai", "claude")
_KEY_HELP = {
    "gemini": 'Tạo key miễn phí (không cần thẻ): <a href="https://aistudio.google.com/apikey">'
              "aistudio.google.com/apikey</a> → <b>Create API key</b>.",
    "openai": 'Tạo key: <a href="https://platform.openai.com/api-keys">platform.openai.com/api-keys</a> '
              "(cần nạp tiền).",
    "claude": 'Tạo key: <a href="https://platform.claude.com/settings/keys">platform.claude.com</a> '
              "(cần nạp tiền). Model mặc định: claude-opus-5-5.",
}


class SettingsDialog(QDialog):
    def __init__(self, controller: AppController, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cài đặt")
        self.setMinimumSize(600, 640)
        self._ctrl = controller
        settings = controller.settings
        # Giá trị đang sửa của từng bộ dịch (chỉ ghi vào settings khi bấm Lưu)
        self._keys = {p: settings.api_key(p) for p in _KEY_PROVIDERS}
        self._models = {p: settings.model(p) for p in _KEY_PROVIDERS}
        self._shown: str | None = None

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.addWidget(self._build_subtitles(settings))
        layout.addWidget(self._build_translation(settings))
        layout.addWidget(self._build_cookies(settings))
        layout.addWidget(self._build_audio(settings))
        info = QLabel(f"Cài đặt (kể cả API key) chỉ lưu trên máy này: {paths.config_dir()}\n"
                      f"ffmpeg và model AI lưu tại: {paths.data_dir()}")
        info.setObjectName("muted")
        info.setWordWrap(True)
        layout.addWidget(info)
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(body)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Lưu")
        buttons.button(QDialogButtonBox.Cancel).setText("Huỷ")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        outer = QVBoxLayout(self)
        outer.addWidget(scroll, 1)
        outer.addWidget(buttons)

        controller.key_checked.connect(self._on_key_checked)
        self._on_provider_changed()

    # ---------- các nhóm ----------
    def _build_subtitles(self, settings: Settings) -> QGroupBox:
        box = QGroupBox("Phụ đề từ giọng nói")
        form = QFormLayout(box)
        self._whisper = QComboBox()
        for code, label in _WHISPER_MODELS.items():
            self._whisper.addItem(label, code)
        self._whisper.setCurrentIndex(max(0, self._whisper.findData(settings.whisper_model)))
        form.addRow("Model Whisper:", self._whisper)
        note = QLabel("Đổi model lần đầu sẽ tải thêm model đó (~1,5–3 GB, chỉ tải một lần).")
        note.setObjectName("muted")
        note.setWordWrap(True)
        form.addRow("", note)
        self._zh_style = QCheckBox("Tiếng Trung: bỏ dấu ，。 (thay bằng khoảng trắng), giữ ？！")
        self._zh_style.setToolTip("Kiểu phụ đề phổ biến trên Douyin / phim Trung. Bản gửi đi dịch vẫn giữ dấu câu.")
        self._zh_style.setChecked(settings.zh_subtitle_style)
        form.addRow("Dấu câu:", self._zh_style)
        return box

    def _build_translation(self, settings: Settings) -> QGroupBox:
        box = QGroupBox("Dịch phụ đề")
        form = QFormLayout(box)
        self._provider = QComboBox()
        for code, label in PROVIDERS.items():
            self._provider.addItem(label, code)
        self._provider.setCurrentIndex(max(0, self._provider.findData(settings.translator)))
        self._provider.currentIndexChanged.connect(self._on_provider_changed)
        form.addRow("Bộ dịch chính:", self._provider)

        self._key_edit = QLineEdit()
        self._key_edit.setEchoMode(QLineEdit.Password)
        self._key_edit.setPlaceholderText("Dán API key vào đây")
        self._show_key = QPushButton("Hiện")
        self._show_key.setCheckable(True)
        self._show_key.toggled.connect(
            lambda on: (self._key_edit.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password),
                        self._show_key.setText("Ẩn" if on else "Hiện")))
        self._check_btn = QPushButton("Kiểm tra key")
        self._check_btn.clicked.connect(self._on_check_key)
        key_row = QHBoxLayout()
        key_row.addWidget(self._key_edit, 1)
        key_row.addWidget(self._show_key)
        key_row.addWidget(self._check_btn)
        self._key_label = QLabel("API key:")
        form.addRow(self._key_label, key_row)

        self._model_edit = QLineEdit()
        self._model_edit.setPlaceholderText("Để trống — bấm “Kiểm tra key” để app tự chọn")
        self._model_label = QLabel("Model:")
        form.addRow(self._model_label, self._model_edit)

        self._key_help = QLabel()
        self._key_help.setOpenExternalLinks(True)
        self._key_help.setTextFormat(Qt.RichText)
        self._key_help.setWordWrap(True)
        self._check_result = QLabel()
        self._check_result.setWordWrap(True)
        form.addRow("", self._key_help)
        form.addRow("", self._check_result)

        fallback = QLabel("Khi chưa có key, hết lượt miễn phí hoặc lỗi, app tự chuyển sang Google Dịch "
                          "và ghi rõ trong nhật ký.")
        fallback.setObjectName("muted")
        fallback.setWordWrap(True)
        form.addRow("", fallback)

        self._glossary = QPlainTextEdit(settings.glossary)
        self._glossary.setPlaceholderText("Mỗi dòng: gốc = bản dịch\nVí dụ:\n彪姐 = chị Bưu\n小明 = Tiểu Minh")
        self._glossary.setFixedHeight(110)
        form.addRow("Thuật ngữ /\ntên riêng:", self._glossary)
        self._cast_audio = QCheckBox("Gửi âm thanh cho AI để nhận ra giọng từng nhân vật (xưng hô đúng hơn)")
        self._cast_audio.setToolTip("Trước khi dịch, AI phân tích ai nói câu nào, nói với ai. Có nghe âm thanh thì "
                                    "phân biệt nhân vật chính xác hơn. Âm thanh được gửi lên máy chủ của bộ dịch.")
        self._cast_audio.setChecked(settings.cast_audio)
        form.addRow("Nhân vật:", self._cast_audio)
        return box

    def _build_cookies(self, settings: Settings) -> QGroupBox:
        box = QGroupBox("Cookie cho Douyin")
        self._rb_edge = QRadioButton("Đọc từ Edge (cần đóng Edge trước khi tải)")
        self._rb_file = QRadioButton("Dùng file cookies.txt")
        self._rb_none = QRadioButton("Không dùng cookie")
        group = QButtonGroup(self)
        for rb in (self._rb_edge, self._rb_file, self._rb_none):
            group.addButton(rb)
        self._cookie_path = QLineEdit(settings.cookies_file)
        self._cookie_path.setPlaceholderText("Chọn file cookies.txt xuất từ extension…")
        browse = QPushButton("Chọn…")
        browse.clicked.connect(self._pick_cookie_file)
        file_row = QHBoxLayout()
        file_row.addWidget(self._cookie_path, 1)
        file_row.addWidget(browse)
        hint = QLabel("TikTok không cần cookie. Nếu đọc từ Edge bị lỗi, dùng extension "
                      "“Get cookies.txt LOCALLY” để xuất cookie của douyin.com.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        cl = QVBoxLayout(box)
        for w in (self._rb_edge, self._rb_file):
            cl.addWidget(w)
        cl.addLayout(file_row)
        cl.addWidget(self._rb_none)
        cl.addWidget(hint)
        {"edge": self._rb_edge, "file": self._rb_file, "none": self._rb_none}[settings.cookie_source].setChecked(True)
        self._rb_file.toggled.connect(lambda on: self._cookie_path.setEnabled(on))
        self._cookie_path.setEnabled(self._rb_file.isChecked())
        return box

    def _build_audio(self, settings: Settings) -> QGroupBox:
        box = QGroupBox("Âm thanh")
        self._bitrate = QComboBox()
        for kbps in _BITRATES:
            self._bitrate.addItem(f"{kbps} kbps", kbps)
        self._bitrate.setCurrentIndex(max(0, self._bitrate.findData(settings.mp3_bitrate_kbps)))
        QFormLayout(box).addRow("Chất lượng MP3:", self._bitrate)
        return box

    # ---------- xử lý ----------
    def _remember_current(self) -> None:
        if self._shown in _KEY_PROVIDERS:
            self._keys[self._shown] = self._key_edit.text().strip()
            self._models[self._shown] = self._model_edit.text().strip()

    def _on_provider_changed(self) -> None:
        self._remember_current()
        provider = self._provider.currentData()
        self._shown = provider
        needs_key = provider in _KEY_PROVIDERS
        for w in (self._key_label, self._key_edit, self._show_key, self._check_btn,
                  self._model_label, self._model_edit, self._key_help):
            w.setVisible(needs_key)
        self._check_result.setText("")
        self._check_result.setVisible(False)
        if needs_key:
            self._key_edit.setText(self._keys[provider])
            self._model_edit.setText(self._models[provider])
            self._key_help.setText(_KEY_HELP[provider])

    def _on_check_key(self) -> None:
        provider = self._provider.currentData()
        self._check_btn.setEnabled(False)
        self._check_result.setText("Đang kiểm tra…")
        self._check_result.setVisible(True)
        self._ctrl.check_key(provider, self._key_edit.text(), self._model_edit.text().strip())

    def _on_key_checked(self, provider: str, ok: bool, model: str, message: str) -> None:
        self._check_btn.setEnabled(True)
        if provider != self._provider.currentData():
            return
        color = "#15803d" if ok else "#b91c1c"
        self._check_result.setText(f'<span style="color:{color}">{"✓" if ok else "✗"} {message}</span>')
        if ok and model:
            self._model_edit.setText(model)

    def _pick_cookie_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file cookies.txt", self._cookie_path.text(),
                                              "File cookie (*.txt);;Tất cả (*.*)")
        if path:
            self._cookie_path.setText(path)
            self._rb_file.setChecked(True)

    def done(self, result: int) -> None:
        try:
            self._ctrl.key_checked.disconnect(self._on_key_checked)
        except (RuntimeError, TypeError):
            pass
        super().done(result)

    def apply_to(self, settings: Settings) -> None:
        self._remember_current()
        settings.translator = self._provider.currentData()
        for p in _KEY_PROVIDERS:
            setattr(settings, f"{p}_key", self._keys[p])
            setattr(settings, f"{p}_model", self._models[p])
        settings.glossary = self._glossary.toPlainText().strip()
        settings.cast_audio = self._cast_audio.isChecked()
        settings.cookie_source = ("edge" if self._rb_edge.isChecked()
                                  else "file" if self._rb_file.isChecked() else "none")
        settings.cookies_file = self._cookie_path.text().strip()
        settings.mp3_bitrate_kbps = int(self._bitrate.currentData())
        settings.whisper_model = self._whisper.currentData()
        settings.zh_subtitle_style = self._zh_style.isChecked()
