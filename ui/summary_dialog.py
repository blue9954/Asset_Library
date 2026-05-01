"""
ui/summary_dialog.py — 작업 완료 요약 다이얼로그
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)

from core.batch_runner import BatchSummary
from ui.progress_dialog import _fmt_time
from utils.file_ops import open_in_explorer


class SummaryDialog(QDialog):
    def __init__(
        self,
        summary: BatchSummary,
        failed_txt: Path | None,
        workspace: Path,
        parent=None,
    ):
        super().__init__(parent)
        self._workspace  = workspace
        self._failed_txt = failed_txt
        self._setup_ui(summary)

    def _setup_ui(self, s: BatchSummary) -> None:
        self.setWindowTitle("작업 완료")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)

        # 제목
        title = QLabel("작업 완료")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 16px; font-weight: bold;")
        layout.addWidget(title)

        # 구분선
        line = QLabel("─" * 40)
        line.setObjectName("dim")
        line.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(line)

        # 통계
        stats = [
            ("성공",   str(s.success),        "#4caf50"),
            ("실패",   str(s.failed),          "#c94040" if s.failed else None),
            ("불량 제거", str(s.blank_removed), "#d4a017" if s.blank_removed else None),
            ("건너뜀", str(s.skipped),         None),
            ("소요시간", _fmt_time(s.elapsed_seconds), None),
        ]
        for label, value, color in stats:
            row = QHBoxLayout()
            lbl = QLabel(f"{label}:")
            lbl.setFixedWidth(80)
            lbl.setObjectName("dim")
            val = QLabel(value)
            if color:
                val.setStyleSheet(f"color: {color}; font-weight: bold;")
            row.addWidget(lbl)
            row.addWidget(val)
            row.addStretch()
            layout.addLayout(row)

        layout.addWidget(QLabel("─" * 40))

        # 실패 목록 파일
        if self._failed_txt:
            txt_label = QLabel(f"실패 목록: {self._failed_txt.name}")
            txt_label.setObjectName("dim")
            layout.addWidget(txt_label)

        # 버튼
        btn_row = QHBoxLayout()
        if self._failed_txt:
            btn_folder = QPushButton("폴더 열기")
            btn_folder.setObjectName("secondary")
            btn_folder.clicked.connect(lambda: open_in_explorer(self._workspace))
            btn_row.addWidget(btn_folder)
        btn_row.addStretch()
        btn_ok = QPushButton("확인")
        btn_ok.clicked.connect(self.accept)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)
