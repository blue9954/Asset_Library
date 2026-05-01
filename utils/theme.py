"""
utils/theme.py — 다크 / 라이트 QSS 테마
"""
from __future__ import annotations

from PySide6.QtWidgets import QApplication

# ──────────────────────────────────────────────────
# 색상 팔레트
# ──────────────────────────────────────────────────
_DARK = {
    "bg":          "#1e1e1e",
    "bg_alt":      "#252526",
    "bg_panel":    "#2d2d30",
    "border":      "#3f3f46",
    "text":        "#d4d4d4",
    "text_dim":    "#858585",
    "accent":      "#007acc",
    "accent_hover":"#1a86d4",
    "error":       "#c94040",
    "warn":        "#d4a017",
    "success":     "#4caf50",
    "card_bg":     "#2d2d30",
    "card_hover":  "#3c3c3f",
    "card_select": "#094771",
    "scrollbar":   "#424242",
}

_LIGHT = {
    "bg":          "#f3f3f3",
    "bg_alt":      "#ffffff",
    "bg_panel":    "#e8e8e8",
    "border":      "#cccccc",
    "text":        "#1e1e1e",
    "text_dim":    "#6e6e6e",
    "accent":      "#007acc",
    "accent_hover":"#005fa3",
    "error":       "#c94040",
    "warn":        "#b8860b",
    "success":     "#2e7d32",
    "card_bg":     "#ffffff",
    "card_hover":  "#e5f3fb",
    "card_select": "#cce5f7",
    "scrollbar":   "#c1c1c1",
}


def _qss(p: dict) -> str:
    return f"""
QMainWindow, QDialog, QWidget {{
    background-color: {p['bg']};
    color: {p['text']};
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}}
QTreeView, QListView, QTableView {{
    background-color: {p['bg_alt']};
    border: 1px solid {p['border']};
    color: {p['text']};
    selection-background-color: {p['accent']};
    selection-color: white;
}}
QTreeView::item:hover, QListView::item:hover {{
    background-color: {p['card_hover']};
}}
QScrollArea, QScrollBar:vertical, QScrollBar:horizontal {{
    background: {p['bg']};
}}
QScrollBar::handle {{
    background: {p['scrollbar']};
    border-radius: 4px;
    min-height: 20px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QPushButton {{
    background-color: {p['accent']};
    color: white;
    border: none;
    border-radius: 4px;
    padding: 6px 14px;
}}
QPushButton:hover {{ background-color: {p['accent_hover']}; }}
QPushButton:disabled {{ background-color: {p['border']}; color: {p['text_dim']}; }}
QPushButton#secondary {{
    background-color: {p['bg_panel']};
    color: {p['text']};
    border: 1px solid {p['border']};
}}
QPushButton#secondary:hover {{ background-color: {p['card_hover']}; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {p['bg_alt']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 3px;
    padding: 3px 6px;
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border-color: {p['accent']};
}}
QGroupBox {{
    border: 1px solid {p['border']};
    border-radius: 4px;
    margin-top: 8px;
    padding-top: 8px;
    color: {p['text_dim']};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 4px;
}}
QProgressBar {{
    background-color: {p['bg_alt']};
    border: 1px solid {p['border']};
    border-radius: 4px;
    text-align: center;
    color: {p['text']};
}}
QProgressBar::chunk {{
    background-color: {p['accent']};
    border-radius: 3px;
}}
QLabel#dim {{ color: {p['text_dim']}; font-size: 11px; }}
QLabel#error {{ color: {p['error']}; }}
QLabel#success {{ color: {p['success']}; }}
QSplitter::handle {{ background: {p['border']}; }}
QStatusBar {{ background: {p['bg_alt']}; border-top: 1px solid {p['border']}; }}
QMenuBar {{ background-color: {p['bg_alt']}; color: {p['text']}; }}
QMenuBar::item:selected {{ background-color: {p['accent']}; color: white; }}
QMenu {{ background-color: {p['bg_panel']}; color: {p['text']}; border: 1px solid {p['border']}; }}
QMenu::item:selected {{ background-color: {p['accent']}; color: white; }}
QToolBar {{ background: {p['bg_alt']}; border-bottom: 1px solid {p['border']}; spacing: 4px; }}
QTabWidget::pane {{ border: 1px solid {p['border']}; }}
QTabBar::tab {{
    background: {p['bg_panel']}; color: {p['text_dim']};
    padding: 6px 14px; border: 1px solid {p['border']};
    border-bottom: none; border-radius: 4px 4px 0 0;
}}
QTabBar::tab:selected {{ background: {p['bg_alt']}; color: {p['text']}; }}
QCheckBox {{ color: {p['text']}; spacing: 6px; }}
QSlider::groove:horizontal {{
    background: {p['border']}; height: 4px; border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {p['accent']}; width: 14px; height: 14px;
    margin: -5px 0; border-radius: 7px;
}}
"""


def apply_theme(theme: str = "dark") -> None:
    """앱에 다크 또는 라이트 테마를 적용합니다."""
    app = QApplication.instance()
    if not app:
        return
    palette = _DARK if theme == "dark" else _LIGHT
    app.setStyleSheet(_qss(palette))


def get_color(key: str, theme: str = "dark") -> str:
    """특정 색상 코드를 반환합니다."""
    palette = _DARK if theme == "dark" else _LIGHT
    return palette.get(key, "#ffffff")
