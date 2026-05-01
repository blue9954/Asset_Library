"""
ui/file_info_dialog.py — 파일 상세 정보 다이얼로그
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

from core.scanner import SBSFileInfo
from utils.file_ops import copy_to_clipboard, format_size, open_in_explorer


class FileInfoDialog(QDialog):
    def __init__(self, info: SBSFileInfo, parent=None):
        super().__init__(parent)
        self._info = info
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setWindowTitle(f"파일 정보 — {self._info.stem}")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)

        # 폼
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(8)

        def _row(label: str, value: str, color: str | None = None) -> None:
            lbl = QLabel(value)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lbl.setWordWrap(True)
            if color:
                lbl.setStyleSheet(f"color: {color};")
            form.addRow(QLabel(label), lbl)

        _row("파일명",    self._info.stem + ".sbs")
        _row("SBS 경로",  str(self._info.sbs_path))
        _row("SBSAR",     str(self._info.sbsar_path) if self._info.has_sbsar else "없음",
             color=None if self._info.has_sbsar else "#858585")
        _row("썸네일",    str(self._info.thumbnail_path) if self._info.has_thumbnail else "없음",
             color=None if self._info.has_thumbnail else "#858585")
        _row("파일 크기", format_size(self._info.file_size))
        _row("최종 수정", self._info.modified_at.strftime("%Y-%m-%d %H:%M:%S"))

        # 해시 상태
        if self._info.hash_path.exists():
            hash_status = "변경됨" if self._info.hash_changed else "변경 없음"
            hash_color  = "#d4a017" if self._info.hash_changed else "#4caf50"
        else:
            hash_status = "신규 (해시 없음)"
            hash_color  = "#858585"
        _row("해시 상태", hash_status, color=hash_color)

        # 렌더 상태
        if self._info.has_thumbnail:
            render_status, render_color = "완료", "#4caf50"
        elif self._info.hash_changed:
            render_status, render_color = "재렌더 필요", "#d4a017"
        else:
            render_status, render_color = "미생성", "#858585"
        _row("렌더 상태", render_status, color=render_color)

        layout.addLayout(form)
        layout.addSpacing(12)

        # 버튼 행
        btn_row = QHBoxLayout()
        btn_folder = QPushButton("폴더 열기")
        btn_folder.setObjectName("secondary")
        btn_folder.clicked.connect(lambda: open_in_explorer(self._info.sbs_path.parent))
        btn_row.addWidget(btn_folder)

        btn_copy_sbsar = QPushButton("SBSAR 경로 복사")
        btn_copy_sbsar.setObjectName("secondary")
        btn_copy_sbsar.setEnabled(self._info.has_sbsar)
        if self._info.has_sbsar:
            btn_copy_sbsar.clicked.connect(
                lambda: copy_to_clipboard(str(self._info.sbsar_path))
            )
        btn_row.addWidget(btn_copy_sbsar)

        btn_copy_sbs = QPushButton("SBS 경로 복사")
        btn_copy_sbs.setObjectName("secondary")
        btn_copy_sbs.clicked.connect(
            lambda: copy_to_clipboard(str(self._info.sbs_path))
        )
        btn_row.addWidget(btn_copy_sbs)

        btn_row.addStretch()
        btn_close = QPushButton("닫기")
        btn_close.clicked.connect(self.accept)
        btn_row.addWidget(btn_close)

        layout.addLayout(btn_row)
