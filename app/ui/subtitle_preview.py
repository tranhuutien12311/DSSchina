"""Xem trước phụ đề vừa xuất: bảng thời gian | nội dung, dòng cần xem lại được tô màu."""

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
        self.resize(760, 600)
        self._ctrl = controller

        self._picker = QComboBox()
        for path in files:
            self._picker.addItem(path.name, str(path))
        self._picker.currentIndexChanged.connect(self._show_current)
        open_btn = QPushButton("Mở file")
        open_btn.setToolTip("Mở bằng chương trình mặc định của Windows")
        open_btn.clicked.connect(self._open_current)
        top = QHBoxLayout()
        top.addWidget(QLabel("File:"))
        top.addWidget(self._picker, 1)
        top.addWidget(open_btn)

        self._summary = QLabel()
        self._summary.setWordWrap(True)
        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["#", "Bắt đầu", "Kết thúc", "Nội dung"])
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

        warn_brush = QBrush(QColor(250, 204, 21, 90))
        self._table.setRowCount(len(segments))
        for row, seg in enumerate(segments):
            cells = [str(row + 1), _fmt(seg.start), _fmt(seg.end), seg.text]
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

    def _open_current(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(self._picker.currentData()))
