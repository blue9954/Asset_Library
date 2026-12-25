"""
ui/scan_worker.py — 파일 스캔 백그라운드 워커 (형식별 스캔은 ui/asset_modes.py 참고)
"""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from core.config import AppConfig
from core.hasher import update_changed_flags
from ui.asset_modes import MODES


class ScanWorker(QThread):
    """
    Signals
    -------
    progress(count, filename)   파일 발견 시마다 발송
    finished(list)              스캔 완료 후 파일 정보 목록 발송
    """
    progress = Signal(int, str)
    finished = Signal(list)

    def __init__(self, root: Path, mode: str, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self._root = root
        self._mode = mode
        self._cfg  = cfg

    def run(self) -> None:
        try:
            results = MODES[self._mode].scan(self._root, self._cfg, self.progress.emit)
            results = update_changed_flags(results)
        except Exception:
            logging.exception("파일 스캔 실패: %s (%s)", self._root, self._mode)
            results = []

        self.finished.emit(results)
