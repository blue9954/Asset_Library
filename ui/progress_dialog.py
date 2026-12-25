"""
ui/progress_dialog.py — 배치 처리 프로그래스 다이얼로그
"""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QProgressBar,
    QPushButton, QVBoxLayout,
)

from core.batch_runner import BatchSummary, FileResult


class ProgressDialog(QDialog):
    """
    배치 렌더링 진행 상황을 표시하는 다이얼로그.

    Signals
    -------
    cancel_requested    취소 버튼 또는 Esc — 러너의 cancel() 에 연결
    """
    cancel_requested = Signal()

    def __init__(self, total: int, parent=None):
        super().__init__(parent)
        self._total     = total
        self._current   = 0
        self._cancelled = False
        self._finished  = False
        self._start_ts  = time.monotonic()
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setWindowTitle("썸네일 생성 중…")
        self.setMinimumWidth(520)
        self.setWindowFlags(
            Qt.WindowType.Dialog |
            Qt.WindowType.WindowTitleHint |
            Qt.WindowType.CustomizeWindowHint
        )

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # 현재 파일명
        self._file_label = QLabel("준비 중…")
        self._file_label.setWordWrap(True)
        layout.addWidget(self._file_label)

        # 프로그래스바
        self._bar = QProgressBar()
        self._bar.setRange(0, self._total)
        self._bar.setValue(0)
        layout.addWidget(self._bar)

        # 카운트 + ETA 행
        count_row = QHBoxLayout()
        self._count_label = QLabel(f"0 / {self._total}")
        self._eta_label   = QLabel("ETA: 계산 중…")
        self._eta_label.setObjectName("dim")
        count_row.addWidget(self._count_label)
        count_row.addStretch()
        count_row.addWidget(self._eta_label)
        layout.addLayout(count_row)

        # 실시간 로그
        self._log = QPlainTextEdit()
        self._log.setReadOnly(True)
        self._log.setMaximumBlockCount(200)
        self._log.setMinimumHeight(120)
        layout.addWidget(self._log)

        # 취소 버튼
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self._cancel_btn = QPushButton("취소")
        self._cancel_btn.clicked.connect(self._on_cancel)
        btn_row.addWidget(self._cancel_btn)
        layout.addLayout(btn_row)

    # ── 공개 API (BatchRunner 시그널과 연결) ──────
    def on_progress(self, current: int, total: int, filename: str) -> None:
        self._current = current
        self._bar.setMaximum(total)
        self._bar.setValue(current)
        self._count_label.setText(f"{current} / {total}")
        self._file_label.setText(f"처리 중: {filename}")

        elapsed = time.monotonic() - self._start_ts
        if current > 0:
            eta = elapsed / current * (total - current)
            self._eta_label.setText(f"ETA: {_fmt_time(eta)}")

    def on_file_completed(self, result: FileResult) -> None:
        icon = "✓" if result.is_success else "✗"
        msg  = f"{icon} [{result.tag}] {result.info.sbs_path.name}"
        if result.error_msg:
            msg += f"\n  → {result.error_msg}"
        self._log.appendPlainText(msg)

    def on_batch_finished(self, summary: BatchSummary) -> None:
        self._finished = True
        elapsed = summary.elapsed_seconds
        self._file_label.setText(
            f"완료  |  성공 {summary.success}개  실패 {summary.failed}개  "
            f"소요 {_fmt_time(elapsed)}"
        )
        self._eta_label.setText("")

        if self._cancelled:
            # 취소된 경우: 닫기 버튼으로 전환해 사용자가 직접 닫도록 함
            self._cancel_btn.setText("닫기")
            self._cancel_btn.setEnabled(True)
            self._cancel_btn.clicked.disconnect()
            self._cancel_btn.clicked.connect(self.accept)
        else:
            # 정상 완료: 다이얼로그 자동 닫기
            self.accept()

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def on_runner_stopped(self) -> None:
        """러너가 완료 신호 없이 종료된 경우 다이얼로그가 열린 채 남지 않게 합니다."""
        if not self._finished:
            self._finished = True
            self.accept()

    def reject(self) -> None:
        """Esc: 실행 중이면 창만 닫지 않고 취소를 요청합니다."""
        if self._finished:
            super().reject()
        else:
            self._on_cancel()

    def _on_cancel(self) -> None:
        if self._cancelled:
            return
        self._cancelled = True
        self._cancel_btn.setEnabled(False)
        self._file_label.setText("취소 중… 현재 파일 완료 후 중단됩니다.")
        self.cancel_requested.emit()


def _fmt_time(seconds: float) -> str:
    s = int(seconds)
    if s < 60:
        return f"{s}초"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m}분 {s}초"
    h, m = divmod(m, 60)
    return f"{h}시간 {m}분"
