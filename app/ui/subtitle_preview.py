"""Xem trước phụ đề vừa xuất: bảng thời gian | nội dung (| bản so sánh), dòng cần xem lại được tô màu."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.core.controller import AppController

_LINE_NO = re.compile(r"Dòng (\d+)")


def _fmt(seconds: float) -> str:
    minutes, secs = divmod(seconds, 60)
    return f"{int(minutes):02d}:{secs:06.3f}".replace(".", ",")


class SubtitlePreviewDialog(QDialog):
    def __init__(self, controller: AppController, files: list[Path], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Xem trước phụ đề")
        self.resize(980, 640)
        self._ctrl = controller

        self._picker = QComboBox()
        for path in files:
            self._picker.addItem(path.name, str(path))
        self._picker.currentIndexChanged.connect(self._show_current)
        open_btn = QPushButton("Mở file")
        open_btn.setToolTip("Mở bằng chương trình mặc định của Windows")
        open_btn.clicked.connect(self._open_current)
        # So sánh song song: gốc | bản dịch (mặc định file thứ hai nếu có)
        self._compare = QComboBox()
        self._compare.addItem("(không so sánh)", "")
        for path in files:
            self._compare.addItem(path.name, str(path))
        if len(files) > 1:
            self._compare.setCurrentIndex(2)
        self._compare.currentIndexChanged.connect(self._show_current)
        top = QHBoxLayout()
        top.addWidget(QLabel("File:"))
        top.addWidget(self._picker, 1)
        top.addWidget(open_btn)
        cmp_row = QHBoxLayout()
        cmp_row.addWidget(QLabel("So sánh với:"))
        cmp_row.addWidget(self._compare, 1)

        self._summary = QLabel()
        self._summary.setWordWrap(True)
        self._table = QTableWidget(0, 4)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setWordWrap(True)
        header = self._table.horizontalHeader()
        for col in range(3):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)

        close_btn = QPushButton("Đóng")
        close_btn.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(close_btn)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(cmp_row)
        layout.addWidget(self._summary)
        layout.addWidget(self._table, 1)
        layout.addLayout(bottom)
        self._show_current()

    def _show_current(self) -> None:
        path = Path(self._picker.currentData())
        try:
            segments, warnings = self._ctrl.read_subtitles(path)
        except OSError as exc:
            self._summary.setText(f"Không đọc được file: {exc}")
            self._table.setRowCount(0)
            return
        flagged: dict[int, list[str]] = {}
        for w in warnings:
            m = _LINE_NO.match(w)
            if m:
                flagged.setdefault(int(m.group(1)), []).append(w)
        if warnings:
            self._summary.setText(f"{len(segments)} dòng · ⚠ {len(warnings)} dòng cần xem lại "
                                  "(tô vàng — rê chuột để xem lý do).")
        else:
            self._summary.setText(f"{len(segments)} dòng · ✓ không thấy dòng chồng thời gian, trống "
                                  "hay hiện quá nhanh.")

        other = self._compare_texts(path, segments)
        speakers = self._ctrl.speaker_labels(path, segments)  # None nếu chưa phân tích nhân vật
        headers = ["#", "Bắt đầu", "Kết thúc"]
        if speakers is not None:
            headers.append("Nhân vật (nói → nghe)")
        first_text = len(headers)
        headers.append(path.name if other is not None else "Nội dung")
        if other is not None:
            headers.append(Path(self._compare.currentData()).name)
        self._table.setColumnCount(len(headers))
        self._table.setHorizontalHeaderLabels(headers)
        header = self._table.horizontalHeader()
        for col in range(3, first_text):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        for col in range(first_text, len(headers)):
            header.setSectionResizeMode(col, QHeaderView.Stretch)

        warn_brush = QBrush(QColor(250, 204, 21, 90))
        self._table.setRowCount(len(segments))
        for row, seg in enumerate(segments):
            cells = [str(row + 1), _fmt(seg.start), _fmt(seg.end)]
            if speakers is not None:
                cells.append(speakers[row])
            cells.append(seg.text)
            if other is not None:
                cells.append(other[row])
            for col, value in enumerate(cells):
                item = QTableWidgetItem(value)
                if col < 3:
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                reasons = flagged.get(row + 1)
                if reasons:
                    item.setBackground(warn_brush)
                    item.setToolTip("\n".join(reasons))
                self._table.setItem(row, col, item)
        self._table.resizeRowsToContents()

    def _compare_texts(self, path: Path, segments) -> list[str] | None:
        """Câu của file so sánh, ghép theo mốc thời gian gần nhất (các file dịch giữ nguyên mốc)."""
        other_path = self._compare.currentData()
        if not other_path or Path(other_path) == path:
            return None
        try:
            others, _ = self._ctrl.read_subtitles(Path(other_path))
        except OSError:
            return None
        if not others:
            return ["" for _ in segments]
        result = []
        for seg in segments:
            best = min(others, key=lambda o: abs(o.start - seg.start))
            result.append(best.text if abs(best.start - seg.start) < 0.5 else "")
        return result

    def _open_current(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(self._picker.currentData()))
