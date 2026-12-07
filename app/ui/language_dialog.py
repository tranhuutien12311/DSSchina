"""Chọn các ngôn ngữ cần dịch: danh sách có tìm kiếm, ngôn ngữ hay dùng ghim lên đầu."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QVBoxLayout, QWidget,
)

from app.core.job import TARGET_LANGUAGES

_SECTION_ROLE = Qt.UserRole + 1


class LanguageDialog(QDialog):
    def __init__(self, selected: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Chọn ngôn ngữ cần dịch")
        self.resize(420, 560)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Tìm ngôn ngữ… (ví dụ: thái, 日本, span)")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._filter)

        self._list = QListWidget()
        chosen = set(selected)
        self._add_section("Hay dùng")
        for lang in TARGET_LANGUAGES:
            if lang.popular:
                self._add_lang(lang, lang.code in chosen)
        self._add_section("Ngôn ngữ khác")
        for lang in TARGET_LANGUAGES:
            if not lang.popular:
                self._add_lang(lang, lang.code in chosen)
        self._list.itemChanged.connect(self._update_count)

        btn_clear = QPushButton("Bỏ chọn hết")
        btn_clear.clicked.connect(lambda: self._set_all(False))
        self._count = QLabel()
        self._count.setObjectName("muted")
        tools = QHBoxLayout()
        tools.addWidget(self._count, 1)
        tools.addWidget(btn_clear)

        note = QLabel("Mỗi ngôn ngữ xuất một file .srt riêng. Danh sách gồm các ngôn ngữ ElevenLabs lồng tiếng được.")
        note.setObjectName("muted")
        note.setWordWrap(True)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Xong")
        buttons.button(QDialogButtonBox.Cancel).setText("Huỷ")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self._search)
        layout.addLayout(tools)
        layout.addWidget(self._list, 1)
        layout.addWidget(note)
        layout.addWidget(buttons)
        self._update_count()
        self._search.setFocus()

    # ---------- dựng danh sách ----------
    def _add_section(self, title: str) -> None:
        item = QListWidgetItem(title)
        item.setFlags(Qt.NoItemFlags)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        item.setData(_SECTION_ROLE, True)
        self._list.addItem(item)

    def _add_lang(self, lang, checked: bool) -> None:
        item = QListWidgetItem(lang.display)
        item.setData(Qt.UserRole, lang.code)
        # chuỗi để tìm: tên Việt, tên bản địa, tên tiếng Anh, mã
        item.setData(Qt.UserRole + 2, f"{lang.label} {lang.native} {lang.english_name} {lang.code}".lower())
        item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
        self._list.addItem(item)

    def _lang_items(self):
        for i in range(self._list.count()):
            item = self._list.item(i)
            if not item.data(_SECTION_ROLE):
                yield item

    # ---------- xử lý ----------
    def _filter(self, text: str) -> None:
        query = text.strip().lower()
        for i in range(self._list.count()):
            item = self._list.item(i)
            if item.data(_SECTION_ROLE):
                item.setHidden(bool(query))
            else:
                item.setHidden(bool(query) and query not in item.data(Qt.UserRole + 2))

    def _set_all(self, checked: bool) -> None:
        for item in self._lang_items():
            item.setCheckState(Qt.Checked if checked else Qt.Unchecked)

    def _update_count(self, *_) -> None:
        self._count.setText(f"Đã chọn {len(self.selected())} ngôn ngữ")

    def selected(self) -> list[str]:
        return [item.data(Qt.UserRole) for item in self._lang_items() if item.checkState() == Qt.Checked]
