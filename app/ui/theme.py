"""Giao diện sáng / tối dựa trên style Fusion của Qt."""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

_COLORS = {
    "light": {
        "window": "#f4f5f7", "base": "#ffffff", "alt": "#eef0f3", "text": "#1d2129",
        "muted": "#5c6370", "button": "#ffffff", "border": "#d5d9e0",
        "accent": "#2563eb", "accent_text": "#ffffff", "ok": "#15803d", "bad": "#b91c1c",
    },
    "dark": {
        "window": "#1e1f22", "base": "#2b2d31", "alt": "#313338", "text": "#e6e7ea",
        "muted": "#a0a4ab", "button": "#2b2d31", "border": "#3f4147",
        "accent": "#4f8cff", "accent_text": "#ffffff", "ok": "#4ade80", "bad": "#f87171",
    },
}


def colors(theme: str) -> dict[str, str]:
    return _COLORS.get(theme, _COLORS["light"])


def apply_theme(app: QApplication, theme: str) -> None:
    c = colors(theme)
    app.setStyle("Fusion")
    pal = QPalette()
    roles = {
        QPalette.Window: c["window"], QPalette.WindowText: c["text"], QPalette.Base: c["base"],
        QPalette.AlternateBase: c["alt"], QPalette.Text: c["text"], QPalette.Button: c["button"],
        QPalette.ButtonText: c["text"], QPalette.ToolTipBase: c["base"], QPalette.ToolTipText: c["text"],
        QPalette.Highlight: c["accent"], QPalette.HighlightedText: c["accent_text"],
        QPalette.PlaceholderText: c["muted"], QPalette.Link: c["accent"],
    }
    for role, value in roles.items():
        pal.setColor(role, QColor(value))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(c["muted"]))
    app.setPalette(pal)
    app.setStyleSheet(f"""
        QWidget {{ font-family: "Segoe UI"; font-size: 10pt; }}
        QGroupBox {{
            border: 1px solid {c['border']}; border-radius: 8px; margin-top: 14px;
            padding: 12px 10px 10px 10px; background: {c['base']};
        }}
        QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; font-weight: 600; }}
        QLineEdit, QComboBox, QPlainTextEdit {{
            border: 1px solid {c['border']}; border-radius: 6px; padding: 5px 7px; background: {c['base']};
        }}
        QLineEdit:focus, QComboBox:focus {{ border-color: {c['accent']}; }}
        QPushButton {{
            border: 1px solid {c['border']}; border-radius: 6px; padding: 6px 14px; background: {c['button']};
        }}
        QPushButton:hover {{ border-color: {c['accent']}; }}
        QPushButton#primary {{
            background: {c['accent']}; color: {c['accent_text']}; border: none;
            font-weight: 600; padding: 8px 24px;
        }}
        QPushButton#primary:disabled {{ background: {c['border']}; color: {c['muted']}; }}
        QProgressBar {{
            border: 1px solid {c['border']}; border-radius: 6px; background: {c['alt']};
            text-align: center; height: 18px;
        }}
        QProgressBar::chunk {{ background: {c['accent']}; border-radius: 5px; }}
        QLabel#title {{ font-size: 15pt; font-weight: 700; }}
        QLabel#muted {{ color: {c['muted']}; }}
        QLabel#badge_ok {{ color: {c['ok']}; font-weight: 600; }}
        QLabel#badge_bad {{ color: {c['bad']}; font-weight: 600; }}
        QLabel#step {{ font-weight: 600; }}
    """)
