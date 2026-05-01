"""
ui/resolution_dialog.py — 텍스처 내보내기 해상도 선택 다이얼로그
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QDialogButtonBox, QLabel,
    QRadioButton, QVBoxLayout, QWidget,
)

_RESOLUTIONS: list[int] = [256, 512, 1024, 2048, 4096]


class ResolutionDialog(QDialog):
    """
    텍스처 내보내기 전에 출력 해상도를 선택하는 팝업입니다.

    사용 예::

        dlg = ResolutionDialog(default=512, parent=self)
        if dlg.exec():
            resolution = dlg.selected_resolution
    """

    def __init__(self, default: int = 512, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("내보내기 해상도 선택")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self.setFixedWidth(280)

        self._selected: int = default if default in _RESOLUTIONS else 512

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(20, 16, 20, 16)

        label = QLabel("텍스처 출력 해상도를 선택하세요:")
        label.setWordWrap(True)
        layout.addWidget(label)

        self._group = QButtonGroup(self)
        for res in _RESOLUTIONS:
            rb = QRadioButton(f"{res} × {res}")
            if res == self._selected:
                rb.setChecked(True)
            self._group.addButton(rb, res)
            layout.addWidget(rb)

        layout.addSpacing(4)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    # ── 공개 API ──────────────────────────────────
    @property
    def selected_resolution(self) -> int:
        return self._selected

    # ── 내부 ──────────────────────────────────────
    def _on_accept(self) -> None:
        btn = self._group.checkedButton()
        if btn is not None:
            self._selected = self._group.id(btn)
        self.accept()
