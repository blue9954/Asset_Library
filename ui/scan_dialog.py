"""
ui/scan_dialog.py — 파일 검색 진행 다이얼로그 (취소 가능)
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout,
)

from core.config import AppConfig
from ui.asset_modes import MODES
from ui.scan_worker import ScanWorker


class ScanDialog(QDialog):
    """백그라운드에서 한 가지 형식을 검색하는 동안 진행 상황을 표시합니다."""

    def __init__(self, root: Path, mode: str, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self._ext    = MODES[mode].file_type
        self._infos: list = []
        self._worker = ScanWorker(root, mode, cfg, self)
        self._worker.progress.connect(self._on_progress)
        self._worker.tag_progress.connect(self._on_tag_progress)
        self._worker.finished.connect(self._on_finished)
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setWindowTitle(f"{self._ext} 파일 스캔 중…")
        self.setMinimumWidth(420)
        self.setWindowFlags(
            Qt.WindowType.Dialog |
            Qt.WindowType.WindowTitleHint |
            Qt.WindowType.CustomizeWindowHint,
        )
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        self._label = QLabel(f"{self._ext} 파일을 탐색하는 중입니다…")
        layout.addWidget(self._label)

        bar = QProgressBar()
        bar.setRange(0, 0)   # indeterminate (marquee)
        layout.addWidget(bar)

        row = QHBoxLayout()
        row.addStretch()
        self._cancel_btn = QPushButton("취소")
        self._cancel_btn.clicked.connect(self._cancel)
        row.addWidget(self._cancel_btn)
        layout.addLayout(row)

    def run(self) -> tuple[list, dict[Path, list[str]]] | None:
        """검색이 끝날 때까지 기다려 (파일 목록, 태그)를 반환합니다. 취소하면 None."""
        self._worker.start()
        self.exec()
        self._worker.wait()
        self.deleteLater()
        return None if self._worker.cancelled else (self._infos, self._worker.tag_map)

    def reject(self) -> None:
        """Esc/Alt+F4: 스캔이 도는 채로 창만 닫히지 않도록 취소를 요청합니다."""
        self._cancel()

    def _cancel(self) -> None:
        self._cancel_btn.setEnabled(False)
        self._label.setText("취소하는 중…")
        self._worker.requestInterruption()

    @property
    def _cancelling(self) -> bool:
        return not self._cancel_btn.isEnabled()

    def _on_progress(self, count: int, name: str) -> None:
        if not self._cancelling:
            self._label.setText(f"{self._ext} 파일 {count}개 발견  |  {name}")

    def _on_tag_progress(self, count: int, total: int) -> None:
        if not self._cancelling:
            self._label.setText(f"{self._ext} 태그 읽는 중 {count} / {total}")

    def _on_finished(self, infos: list) -> None:
        self._infos = infos
        self.accept()
