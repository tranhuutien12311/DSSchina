"""Cửa sổ chính — chỉ hiển thị và chuyển lệnh cho AppController, không chứa logic xử lý."""

from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QCloseEvent, QDesktopServices, QDragEnterEvent, QDropEvent, QGuiApplication
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

from app import APP_NAME, APP_VERSION
from app.core.controller import ERR_EDGE_DECRYPT, ERR_EDGE_LOCKED, AppController
from app.core.job import QUALITY_LABELS, JobResult
from app.core.tasks import INDETERMINATE
from app.ui.language_dialog import LanguageDialog
from app.ui.settings_dialog import SettingsDialog
from app.ui.subtitle_preview import SubtitlePreviewDialog
from app.ui.theme import apply_theme


class MainWindow(QMainWindow):
    def __init__(self, controller: AppController) -> None:
        super().__init__()
        self.ctrl = controller
        self._last_files: list[Path] = []
        self._last_subtitles: list[Path] = []
        self._start_after_ffmpeg = False
        self.setWindowTitle(f"{APP_NAME} — Douyin / TikTok → phụ đề SRT")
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

        # 1. Nguồn: link hoặc file trên máy
        link_box = QGroupBox("1. Nguồn video")
        lb = QVBoxLayout(link_box)
        row = QHBoxLayout()
        self.link_edit = QLineEdit()
        self.link_edit.setPlaceholderText("Dán link Douyin / TikTok, hoặc kéo thả một/nhiều file video / .srt vào đây…")
        self.link_edit.setClearButtonEnabled(True)
        self.btn_paste = QPushButton("Dán")
        self.btn_file = QPushButton("Chọn file…")
        self.btn_file.setToolTip("Chọn một hoặc nhiều video có sẵn trên máy (ví dụ tải bằng Cốc Cốc)")
        row.addWidget(self.link_edit, 1)
        row.addWidget(self.btn_paste)
        row.addWidget(self.btn_file)
        lb.addLayout(row)
        self.cookie_row = QWidget()
        cr = QHBoxLayout(self.cookie_row)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.addWidget(QLabel("Cookie Douyin:"))
        self.cookie_source = QComboBox()
        self.cookie_source.addItem("File cookies.txt", "file")
        self.cookie_source.addItem("Đọc từ Edge", "edge")
        self.cookie_source.addItem("Không dùng", "none")
        self.cookie_source.setToolTip("TikTok thường không cần cookie; Douyin bắt buộc có")
        self.cookie_file_label = QLabel()
        self.cookie_file_label.setObjectName("muted")
        self.cookie_file_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.btn_cookie = QPushButton("Chọn cookies.txt…")
        self.cookie_source.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        cr.addWidget(self.cookie_source)
        cr.addWidget(self.cookie_file_label, 1)
        cr.addWidget(self.btn_cookie)
        cr.addStretch(0)
        lb.addWidget(self.cookie_row)
        self.badge = QLabel()
        self.badge.setWordWrap(True)  # tên file dài không kéo giãn cửa sổ
        self.badge.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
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
        self.model_label = QLabel()
        self.model_label.setObjectName("muted")
        self.cb_srt.setToolTip("Lần đầu dùng, app tải model Whisper large-v3 (~3 GB). Chỉ tải một lần.")
        grid.addWidget(self.cb_mp4, 0, 0)
        grid.addLayout(q_row, 0, 1)
        grid.addWidget(self.cb_mp3, 1, 0, 1, 2)
        grid.addWidget(self.cb_srt, 2, 0)
        grid.addWidget(self.model_label, 2, 1)
        # Dịch phụ đề sang các ngôn ngữ — mỗi ngôn ngữ một file .srt
        lang_row = QHBoxLayout()
        lang_row.setContentsMargins(22, 0, 0, 0)
        self.lang_title = QLabel("Dịch sang:")
        lang_row.addWidget(self.lang_title)
        self.btn_langs = QPushButton()
        self.btn_langs.setToolTip("Chọn các ngôn ngữ cần dịch — mỗi ngôn ngữ một file .srt")
        self.lang_summary = QLabel()
        self.lang_summary.setWordWrap(True)
        self.lang_summary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lang_row.addWidget(self.btn_langs)
        lang_row.addWidget(self.lang_summary, 1)
        grid.addLayout(lang_row, 3, 0, 1, 2)
        self.translator_label = QLabel()
        self.translator_label.setObjectName("muted")
        self.translator_label.setContentsMargins(22, 0, 0, 0)
        grid.addWidget(self.translator_label, 4, 0, 1, 2)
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
        self.dir_hint = QLabel(r"Mỗi video một thư mục riêng bên trong, ví dụ: …\DSSchina\<tên video>\<tên video>.zh.srt")
        self.dir_hint.setObjectName("muted")
        layout.addWidget(self.dir_hint)

        # Nút hành động
        actions = QHBoxLayout()
        self.btn_start = QPushButton("Tải về")
        self.btn_start.setObjectName("primary")
        self.btn_start.setDefault(True)
        self.btn_cancel = QPushButton("Huỷ")
        self.btn_cancel.setEnabled(False)
        self.btn_open = QPushButton("Mở thư mục kết quả")
        self.btn_preview = QPushButton("Xem phụ đề")
        self.btn_preview.setEnabled(False)
        actions.addWidget(self.btn_start)
        actions.addWidget(self.btn_cancel)
        actions.addStretch(1)
        actions.addWidget(self.btn_preview)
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
        self._show_languages()
        self._show_translator()
        self.quality.setCurrentIndex(max(0, self.quality.findData(s.quality)))
        self.setAcceptDrops(True)
        self.link_edit.setAcceptDrops(False)  # để cửa sổ xử lý kéo thả file, không chèn chữ file:///
        self._show_output_dir()
        self._show_cookie()
        self._show_model()
        self._update_theme_button()

    def _connect(self) -> None:
        self.link_edit.textChanged.connect(self._on_link_changed)
        self.link_edit.returnPressed.connect(self._on_start)
        self.btn_paste.clicked.connect(self._on_paste)
        self.btn_file.clicked.connect(self._on_pick_file)
        self.cb_mp4.toggled.connect(self._on_options_changed)
        self.cb_mp3.toggled.connect(self._on_options_changed)
        self.cb_srt.toggled.connect(self._on_options_changed)
        self.btn_langs.clicked.connect(self._on_pick_languages)
        self.quality.currentIndexChanged.connect(self._on_options_changed)
        self.btn_dir.clicked.connect(self._on_pick_dir)
        self.btn_start.clicked.connect(self._on_start)
        self.btn_cancel.clicked.connect(self.ctrl.cancel)
        self.btn_open.clicked.connect(self._on_open_folder)
        self.btn_preview.clicked.connect(self._on_preview)
        self.cookie_source.currentIndexChanged.connect(self._on_cookie_source_changed)
        self.btn_cookie.clicked.connect(self._on_pick_cookie)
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
        sources = self.ctrl.analyze_sources(text)
        source = sources[0]
        self._source = source
        self.cookie_row.setVisible(not source.is_local)
        self._sync_option_states()
        self.btn_start.setText("Bắt đầu dịch" if source.is_subtitle
                               else "Bắt đầu xử lý" if source.is_local else "Tải về")
        if not text.strip():
            self.badge.setText("")
        elif len(sources) > 1 and all(src.is_valid for src in sources):
            names = ", ".join(src.local_file.name for src in sources[:3]) + (" …" if len(sources) > 3 else "")
            self._set_badge(f"✓ {len(sources)} file trên máy, xử lý lần lượt: {names}", ok=True)
        elif source.is_valid:
            self._set_badge(f"✓ {source.label}", ok=True)
        elif source.url:
            self._set_badge("✗ Không phải link Douyin hoặc TikTok", ok=False)
        else:
            self._set_badge("✗ Không phải link, cũng không phải file video / âm thanh / .srt có trên máy",
                            ok=False)

    def _sync_option_states(self) -> None:
        """Bật/tắt các ô theo nguồn: file video có sẵn thì không cần MP4; file .srt thì chỉ dịch."""
        source = getattr(self, "_source", None)
        local = bool(source and source.is_local)
        subtitle = bool(source and source.is_subtitle)
        busy = self.ctrl.busy
        self.cb_mp4.setEnabled(not busy and not local)
        self.cb_mp4.setToolTip("Đã có sẵn video trên máy" if local else "")
        self.quality.setEnabled(not busy and not local and self.cb_mp4.isChecked())
        self.cb_mp3.setEnabled(not busy and not subtitle)
        self.cb_srt.setEnabled(not busy and not subtitle)
        translating = not busy and (subtitle or self.cb_srt.isChecked())
        for w in (self.lang_title, self.btn_langs, self.lang_summary):
            w.setEnabled(translating)

    def _show_languages(self) -> None:
        codes = self.ctrl.ordered_languages(self.ctrl.settings.translate_to)
        self.btn_langs.setText(f"Chọn ngôn ngữ ({len(codes)})…")
        names = [self.ctrl.language_label(c) for c in codes]
        self.lang_summary.setText(", ".join(names) if names else "Không dịch — chỉ xuất phụ đề gốc")
        self.lang_summary.setToolTip("\n".join(names))

    def _on_pick_languages(self) -> None:
        dialog = LanguageDialog(self.ctrl.settings.translate_to, self)
        if dialog.exec():
            self.ctrl.settings.translate_to = dialog.selected()
            self.ctrl.save_settings()
            self._show_languages()

    def _show_translator(self) -> None:
        s = self.ctrl.settings
        if s.translator == "google":
            text = "Bộ dịch: Google Dịch (miễn phí, không theo ngữ cảnh) — đổi trong Cài đặt"
        elif not s.api_key(s.translator):
            text = (f"Bộ dịch: {s.translator.capitalize()} chưa có API key → tạm dùng Google Dịch. "
                    "Nhập key trong Cài đặt.")
        else:
            text = f"Bộ dịch: {s.translator.capitalize()} (dịch theo ngữ cảnh) — đổi trong Cài đặt"
        self.translator_label.setText(text)

    def _on_pick_file(self) -> None:
        start = self.ctrl.settings.last_media_dir or str(Path.home() / "Downloads")
        paths, _ = QFileDialog.getOpenFileNames(self, "Chọn một hoặc nhiều file video / âm thanh", start,
                                                self.ctrl.media_file_filter())
        if paths:
            self._use_local_files(paths)

    def _use_local_files(self, paths: list[str]) -> None:
        self.ctrl.settings.last_media_dir = str(Path(paths[0]).parent)
        self.link_edit.setText(self.ctrl.join_paths(paths))

    # Kéo thả file vào bất kỳ đâu trên cửa sổ
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if not self.ctrl.busy and self._dropped_files(event.mimeData()):
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        paths = self._dropped_files(event.mimeData())
        if paths:
            self._use_local_files(paths)
            event.acceptProposedAction()

    @staticmethod
    def _dropped_files(mime) -> list[str]:
        return [url.toLocalFile() for url in (mime.urls() if mime.hasUrls() else []) if url.isLocalFile()]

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
        self._sync_option_states()

    def _show_cookie(self) -> None:
        s = self.ctrl.settings
        self.cookie_source.blockSignals(True)
        self.cookie_source.setCurrentIndex(max(0, self.cookie_source.findData(s.cookie_source)))
        self.cookie_source.blockSignals(False)
        is_file = s.cookie_source == "file"
        self.btn_cookie.setVisible(is_file)
        self.cookie_file_label.setVisible(is_file)
        self.cookie_file_label.setText(Path(s.cookies_file).name if s.cookies_file else "chưa chọn file")
        self.cookie_file_label.setToolTip(s.cookies_file)

    def _on_cookie_source_changed(self) -> None:
        self.ctrl.settings.cookie_source = self.cookie_source.currentData()
        self.ctrl.save_settings()
        self._show_cookie()

    def _on_pick_cookie(self) -> None:
        s = self.ctrl.settings
        path, _ = QFileDialog.getOpenFileName(self, "Chọn file cookies.txt của douyin.com",
                                              s.cookies_file or str(Path.home() / "Downloads"),
                                              "File cookie (*.txt);;Tất cả (*.*)")
        if path:
            s.cookies_file = str(Path(path))
            s.cookie_source = "file"
            self.ctrl.save_settings()
            self._show_cookie()

    def _show_model(self) -> None:
        self.model_label.setText(f"Model: {self.ctrl.settings.whisper_model} — đổi trong Cài đặt")

    def _on_preview(self) -> None:
        existing = [p for p in self._last_subtitles if p.exists()]
        if existing:
            SubtitlePreviewDialog(self.ctrl, existing, self).exec()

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
        self._start()

    def _start(self, close_edge_first: bool = False) -> None:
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
        problem = self.ctrl.start_job(self.link_edit.text(), close_edge_first=close_edge_first)
        if problem:
            QMessageBox.information(self, APP_NAME, problem)
            return
        self._last_files = []
        self._last_subtitles = []
        self.btn_preview.setEnabled(False)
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
        dialog = SettingsDialog(self.ctrl, self)
        if dialog.exec():
            dialog.apply_to(self.ctrl.settings)
            self.ctrl.save_settings()
            self._show_translator()
            self._show_cookie()
            self._show_model()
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
        for w in (self.btn_start, self.link_edit, self.btn_paste, self.btn_file, self.cookie_source,
                  self.btn_cookie, self.btn_dir, self.btn_update, self.btn_settings):
            w.setEnabled(not busy)
        self._sync_option_states()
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
        self._last_subtitles = list(result.subtitles)
        self.btn_preview.setEnabled(bool(self._last_subtitles))
        self.step_label.setText(f"Xong! Đã lưu {len(result.files)} file.")
        for path in result.files:
            self._append_log(f"  ✓ {path.name}")
        for note in result.notes:
            self._append_log(f"  ! {note}")
        QApplication.alert(self)

    def _on_failed(self, title: str, message: str, detail: str, code: str) -> None:
        self._start_after_ffmpeg = False
        self._finish_progress(reset=True)
        self.step_label.setText(title)
        self._append_log(f"✗ {title}: {message}")
        if detail:
            self._append_log(f"  Chi tiết kỹ thuật: {detail}")

        box = QMessageBox(QMessageBox.Warning, title, message, parent=self)
        box.setTextInteractionFlags(Qt.TextSelectableByMouse)
        extra: list[str] = []
        action = None
        if code == ERR_EDGE_LOCKED:
            extra.append("App có thể đóng Edge giúp bạn rồi tự tải lại.\n"
                         "Lần mở sau, Edge thường khôi phục lại các tab cũ.")
            action = box.addButton("Đóng Edge giúp tôi và tải lại", QMessageBox.AcceptRole)
            box.addButton("Để tôi tự đóng", QMessageBox.RejectRole)
        elif code == ERR_EDGE_DECRYPT:
            action = box.addButton("Mở Cài đặt", QMessageBox.AcceptRole)
            box.addButton("Đóng", QMessageBox.RejectRole)
        else:
            box.addButton("OK", QMessageBox.AcceptRole)
        if detail:
            short = detail if len(detail) <= 300 else detail[:300] + "… (xem đủ trong nhật ký)"
            extra.append(f"Chi tiết kỹ thuật: {short}")
        box.setInformativeText("\n\n".join(extra))
        box.exec()

        if action is not None and box.clickedButton() is action:
            if code == ERR_EDGE_LOCKED:
                self._start(close_edge_first=True)
            elif code == ERR_EDGE_DECRYPT:
                self._on_settings()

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
