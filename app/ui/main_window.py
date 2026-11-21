"""Cửa sổ chính — chỉ hiển thị và chuyển lệnh cho AppController, không chứa logic xử lý."""

from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QCloseEvent, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from app import APP_NAME, APP_VERSION
from app.core.controller import AppController
from app.core.job import QUALITY_LABELS, JobResult
from app.core.tasks import INDETERMINATE
from app.ui.settings_dialog import SettingsDialog
from app.ui.theme import apply_theme


class MainWindow(QMainWindow):
    def __init__(self, controller: AppController) -> None:
        super().__init__()
        self.ctrl = controller
        self._last_files: list[Path] = []
        self._start_after_ffmpeg = False
        self.setWindowTitle(f"{APP_NAME} — Tải video Douyin / TikTok")
        self.setMinimumSize(680, 640)
        self._build()
        self._load_settings_into_widgets()
        self._connect()
        self._refresh_status_bar()
        self._on_link_changed(self.link_edit.text())

    # ================= dựng giao diện =================
    def _build(self) -> None:
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.setSpacing(10)

        # Thanh trên cùng
        top = QHBoxLayout()
        title = QLabel(APP_NAME)
        title.setObjectName("title")
        top.addWidget(title)
        top.addStretch(1)
        self.btn_update = QPushButton("Cập nhật bộ tải")
        self.btn_update.setToolTip("Tải bản yt-dlp mới nhất — dùng khi Douyin/TikTok tải bị lỗi")
        self.btn_settings = QPushButton("Cài đặt")
        self.btn_theme = QPushButton()
        for b in (self.btn_update, self.btn_settings, self.btn_theme):
            top.addWidget(b)
        layout.addLayout(top)

        # 1. Link
        link_box = QGroupBox("1. Link video")
        lb = QVBoxLayout(link_box)
        row = QHBoxLayout()
        self.link_edit = QLineEdit()
        self.link_edit.setPlaceholderText("Dán link Douyin hoặc TikTok (dán cả đoạn chia sẻ cũng được)…")
        self.link_edit.setClearButtonEnabled(True)
        self.btn_paste = QPushButton("Dán")
        row.addWidget(self.link_edit, 1)
        row.addWidget(self.btn_paste)
        lb.addLayout(row)
        self.badge = QLabel()
        lb.addWidget(self.badge)
        layout.addWidget(link_box)

        # 2. Chọn kết quả
        out_box = QGroupBox("2. Chọn kết quả")
        grid = QGridLayout(out_box)
        self.cb_mp4 = QCheckBox("Video MP4")
        self.quality = QComboBox()
        for key, label in QUALITY_LABELS.items():
            self.quality.addItem(label, key)
        self.quality.setToolTip("Không có đúng mức đã chọn thì lấy mức gần nhất thấp hơn")
        q_row = QHBoxLayout()
        q_row.addWidget(QLabel("Chất lượng:"))
        q_row.addWidget(self.quality)
        q_row.addStretch(1)
        self.cb_mp3 = QCheckBox("Âm thanh MP3")
        self.cb_srt = QCheckBox("Phụ đề SRT từ giọng nói (Whisper, chạy GPU)")
        self.cb_srt.setToolTip("Lần đầu dùng, app tải model Whisper large-v3 (~3 GB). Chỉ tải một lần.")
        grid.addWidget(self.cb_mp4, 0, 0)
        grid.addLayout(q_row, 0, 1)
        grid.addWidget(self.cb_mp3, 1, 0, 1, 2)
        grid.addWidget(self.cb_srt, 2, 0, 1, 2)
        grid.setColumnStretch(1, 1)
        layout.addWidget(out_box)

        # 3. Thư mục lưu
        dir_box = QGroupBox("3. Lưu vào")
        dl = QHBoxLayout(dir_box)
        self.dir_label = QLabel()
        self.dir_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.dir_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.btn_dir = QPushButton("Đổi…")
        dl.addWidget(self.dir_label, 1)
        dl.addWidget(self.btn_dir)
        layout.addWidget(dir_box)

        # Nút hành động
        actions = QHBoxLayout()
        self.btn_start = QPushButton("Tải về")
        self.btn_start.setObjectName("primary")
        self.btn_start.setDefault(True)
        self.btn_cancel = QPushButton("Huỷ")
        self.btn_cancel.setEnabled(False)
        self.btn_open = QPushButton("Mở thư mục kết quả")
        actions.addWidget(self.btn_start)
        actions.addWidget(self.btn_cancel)
        actions.addStretch(1)
        actions.addWidget(self.btn_open)
        layout.addLayout(actions)

        # Tiến độ + nhật ký
        self.step_label = QLabel("Sẵn sàng")
        self.step_label.setObjectName("step")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setFormat("%p%")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(2000)
        self.log_view.setPlaceholderText("Nhật ký xử lý sẽ hiện ở đây.")
        layout.addWidget(self.step_label)
        layout.addWidget(self.progress)
        layout.addWidget(self.log_view, 1)

        self.setCentralWidget(root)

    def _load_settings_into_widgets(self) -> None:
        s = self.ctrl.settings
        self.cb_mp4.setChecked(s.want_mp4)
        self.cb_mp3.setChecked(s.want_mp3)
        self.cb_srt.setChecked(s.want_srt)
        self.quality.setCurrentIndex(max(0, self.quality.findData(s.quality)))
        self.quality.setEnabled(s.want_mp4)
        self._show_output_dir()
        self._update_theme_button()

    def _connect(self) -> None:
        self.link_edit.textChanged.connect(self._on_link_changed)
        self.link_edit.returnPressed.connect(self._on_start)
        self.btn_paste.clicked.connect(self._on_paste)
        self.cb_mp4.toggled.connect(self._on_options_changed)
        self.cb_mp3.toggled.connect(self._on_options_changed)
        self.cb_srt.toggled.connect(self._on_options_changed)
        self.quality.currentIndexChanged.connect(self._on_options_changed)
        self.btn_dir.clicked.connect(self._on_pick_dir)
        self.btn_start.clicked.connect(self._on_start)
        self.btn_cancel.clicked.connect(self.ctrl.cancel)
        self.btn_open.clicked.connect(self._on_open_folder)
        self.btn_settings.clicked.connect(self._on_settings)
        self.btn_theme.clicked.connect(self._on_toggle_theme)
        self.btn_update.clicked.connect(self._on_update)

        c = self.ctrl
        c.busy_changed.connect(self._on_busy)
        c.step.connect(self._on_step)
        c.progress.connect(self._on_progress)
        c.log.connect(self._append_log)
        c.job_finished.connect(self._on_job_finished)
        c.task_failed.connect(self._on_failed)
        c.task_cancelled.connect(self._on_cancelled)
        c.info.connect(self._on_info)
        c.ffmpeg_changed.connect(lambda _: self._refresh_status_bar())

    # ================= xử lý sự kiện =================
    def _on_link_changed(self, text: str) -> None:
        if not text.strip():
            self.badge.setText("")
            return
        url, platform = self.ctrl.analyze_link(text)
        if platform is not None:
            self._set_badge(f"✓ {platform.value}", ok=True)
        elif url:
            self._set_badge("✗ Không phải link Douyin hoặc TikTok", ok=False)
        else:
            self._set_badge("✗ Không tìm thấy link trong nội dung đã dán", ok=False)

    def _set_badge(self, text: str, ok: bool) -> None:
        self.badge.setText(text)
        self.badge.setObjectName("badge_ok" if ok else "badge_bad")
        self.badge.style().unpolish(self.badge)
        self.badge.style().polish(self.badge)

    def _on_paste(self) -> None:
        self.link_edit.setText(QGuiApplication.clipboard().text().strip())
        self.link_edit.setFocus()

    def _on_options_changed(self) -> None:
        s = self.ctrl.settings
        s.want_mp4 = self.cb_mp4.isChecked()
        s.want_mp3 = self.cb_mp3.isChecked()
        s.want_srt = self.cb_srt.isChecked()
        s.quality = self.quality.currentData()
        self.quality.setEnabled(s.want_mp4)

    def _on_pick_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Chọn thư mục lưu", self.ctrl.settings.output_dir)
        if folder:
            self.ctrl.settings.output_dir = str(Path(folder))
            self.ctrl.save_settings()
            self._show_output_dir()

    def _show_output_dir(self) -> None:
        self.dir_label.setText(self.ctrl.settings.output_dir)
        self.dir_label.setToolTip(self.ctrl.settings.output_dir)

    def _on_start(self) -> None:
        if self.ctrl.busy:
            return
        if not self.ctrl.has_ffmpeg():
            answer = QMessageBox.question(
                self, "Cần ffmpeg",
                "App cần ffmpeg để ghép video và xử lý âm thanh.\n"
                "Tải ffmpeg bản portable ngay bây giờ (~150 MB, chỉ tải một lần)?",
            )
            if answer == QMessageBox.Yes:
                self._start_after_ffmpeg = True
                self.ctrl.install_ffmpeg()
            return
        problem = self.ctrl.start_job(self.link_edit.text())
        if problem:
            QMessageBox.information(self, APP_NAME, problem)
            return
        self._last_files = []
        self._append_log("—" * 40)

    def _on_open_folder(self) -> None:
        existing = [p for p in self._last_files if p.exists()]
        if existing:
            # Mở Explorer và chọn sẵn file vừa tải
            subprocess.Popen(["explorer", "/select,", str(existing[0])])
            return
        folder = Path(self.ctrl.settings.output_dir)
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _on_settings(self) -> None:
        dialog = SettingsDialog(self.ctrl.settings, self)
        if dialog.exec():
            dialog.apply_to(self.ctrl.settings)
            self.ctrl.save_settings()
            self._append_log("Đã lưu cài đặt.")

    def _on_toggle_theme(self) -> None:
        s = self.ctrl.settings
        s.theme = "dark" if s.theme == "light" else "light"
        apply_theme(QApplication.instance(), s.theme)
        self.ctrl.save_settings()
        self._update_theme_button()
        self._on_link_changed(self.link_edit.text())

    def _update_theme_button(self) -> None:
        self.btn_theme.setText("Giao diện tối" if self.ctrl.settings.theme == "light" else "Giao diện sáng")

    def _on_update(self) -> None:
        if not self.ctrl.busy:
            self.ctrl.update_downloader()

    # ================= tín hiệu từ controller =================
    def _on_busy(self, busy: bool) -> None:
        for w in (self.btn_start, self.link_edit, self.btn_paste, self.cb_mp4, self.cb_mp3, self.cb_srt,
                  self.btn_dir, self.btn_update, self.btn_settings):
            w.setEnabled(not busy)
        self.quality.setEnabled(not busy and self.cb_mp4.isChecked())
        self.btn_cancel.setEnabled(busy)
        if busy:
            self.progress.setValue(0)

    def _on_step(self, text: str) -> None:
        self.step_label.setText(text + "…")
        self._append_log(text)

    def _on_progress(self, value: float) -> None:
        if value == INDETERMINATE:
            self.progress.setRange(0, 0)
        else:
            if self.progress.maximum() == 0:
                self.progress.setRange(0, 1000)
            self.progress.setValue(int(value * 10))

    def _on_job_finished(self, result: JobResult) -> None:
        self._finish_progress()
        self._last_files = list(result.files)
        self.step_label.setText(f"Xong! Đã lưu {len(result.files)} file.")
        for path in result.files:
            self._append_log(f"  ✓ {path.name}")
        for note in result.notes:
            self._append_log(f"  ! {note}")
        QApplication.alert(self)

    def _on_failed(self, title: str, message: str) -> None:
        self._start_after_ffmpeg = False
        self._finish_progress(reset=True)
        self.step_label.setText(title)
        self._append_log(f"✗ {title}: {message}")
        QMessageBox.warning(self, title, message)

    def _on_cancelled(self) -> None:
        self._start_after_ffmpeg = False
        self._finish_progress(reset=True)
        self.step_label.setText("Đã huỷ")
        self._append_log("Đã huỷ.")

    def _on_info(self, title: str, message: str) -> None:
        self._finish_progress()
        self.step_label.setText(title)
        self._append_log(message)
        self._refresh_status_bar()
        if self._start_after_ffmpeg and self.ctrl.has_ffmpeg():
            self._start_after_ffmpeg = False
            self._on_start()
        else:
            QMessageBox.information(self, title, message)

    # ================= tiện ích =================
    def _finish_progress(self, reset: bool = False) -> None:
        self.progress.setRange(0, 1000)
        self.progress.setValue(0 if reset else 1000)

    def _append_log(self, text: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        for line in text.splitlines() or [""]:
            self.log_view.appendPlainText(f"[{stamp}] {line}")

    def _refresh_status_bar(self) -> None:
        try:
            ytdlp = self.ctrl.downloader_version()
        except Exception:
            ytdlp = "lỗi"
        ffmpeg = "có" if self.ctrl.has_ffmpeg() else "chưa có (sẽ hỏi tải khi cần)"
        self.statusBar().showMessage(f"v{APP_VERSION}   ·   yt-dlp {ytdlp}   ·   ffmpeg: {ffmpeg}")

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.ctrl.busy:
            answer = QMessageBox.question(self, APP_NAME, "Đang có tác vụ chạy. Huỷ và thoát?")
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self.ctrl.cancel()
        self.ctrl.save_settings()
        event.accept()
