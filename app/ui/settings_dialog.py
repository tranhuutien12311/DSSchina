"""Màn Cài đặt: cookie Douyin, chất lượng MP3, thư mục dữ liệu."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton, QVBoxLayout, QWidget,
)

from app import paths
from app.config.settings import Settings

_BITRATES = (128, 192, 256, 320)


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Cài đặt")
        self.setMinimumWidth(520)
        self._settings = settings

        # --- Cookie Douyin ---
        cookie_box = QGroupBox("Cookie cho Douyin")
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
                      "“Get cookies.txt LOCALLY” trên Edge để xuất cookie của douyin.com.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        cl = QVBoxLayout(cookie_box)
        cl.addWidget(self._rb_edge)
        cl.addWidget(self._rb_file)
        cl.addLayout(file_row)
        cl.addWidget(self._rb_none)
        cl.addWidget(hint)
        {"edge": self._rb_edge, "file": self._rb_file, "none": self._rb_none}[settings.cookie_source].setChecked(True)
        self._rb_file.toggled.connect(self._sync_enabled)
        self._sync_enabled()

        # --- Âm thanh ---
        audio_box = QGroupBox("Âm thanh")
        self._bitrate = QComboBox()
        for kbps in _BITRATES:
            self._bitrate.addItem(f"{kbps} kbps", kbps)
        self._bitrate.setCurrentIndex(max(0, self._bitrate.findData(settings.mp3_bitrate_kbps)))
        al = QFormLayout(audio_box)
        al.addRow("Chất lượng MP3:", self._bitrate)

        # --- Thông tin ---
        info = QLabel(f"Cài đặt lưu tại: {paths.config_dir()}\n"
                      f"ffmpeg và model AI lưu tại: {paths.data_dir()}")
        info.setObjectName("muted")
        info.setWordWrap(True)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Lưu")
        buttons.button(QDialogButtonBox.Cancel).setText("Huỷ")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(cookie_box)
        layout.addWidget(audio_box)
        layout.addWidget(info)
        layout.addWidget(buttons)

    def _sync_enabled(self) -> None:
        self._cookie_path.setEnabled(self._rb_file.isChecked())

    def _pick_cookie_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file cookies.txt", self._cookie_path.text(),
                                              "File cookie (*.txt);;Tất cả (*.*)")
        if path:
            self._cookie_path.setText(path)
            self._rb_file.setChecked(True)

    def apply_to(self, settings: Settings) -> None:
        if self._rb_edge.isChecked():
            settings.cookie_source = "edge"
        elif self._rb_file.isChecked():
            settings.cookie_source = "file"
        else:
            settings.cookie_source = "none"
        settings.cookies_file = self._cookie_path.text().strip()
        settings.mp3_bitrate_kbps = int(self._bitrate.currentData())
