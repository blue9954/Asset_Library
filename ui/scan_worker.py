"""
ui/scan_worker.py — 파일 스캔 백그라운드 워커 (형식별 스캔은 ui/asset_modes.py 참고)
"""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from core.cancellation import OperationCancelled, cancellable
from core.config import AppConfig
from core.hasher import update_changed_flags
from core.tagger import load_tag_map
from ui.asset_modes import MODES


class ScanWorker(QThread):
    """
    Signals
    -------
    progress(count, filename)   파일 발견 시마다 발송
    tag_progress(count, total)  태그를 읽는 동안 발송
    finished(list)              스캔 완료 후 파일 정보 목록 발송

    requestInterruption() 으로 취소하면 빈 목록을 보내고 cancelled 가 True 가 됩니다.
    finished 이후 tag_map 에 {원본 경로: 태그 목록}이 들어 있습니다.
    """
    progress = Signal(int, str)
    tag_progress = Signal(int, int)
    finished = Signal(list)

    def __init__(self, root: Path, mode: str, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self._root = root
        self._mode = mode
        self._cfg  = cfg
        self.tag_map: dict[Path, list[str]] = {}
        self.cancelled = False

    def run(self) -> None:
        try:
            with cancellable(self.isInterruptionRequested):
                results = MODES[self._mode].scan(self._root, self._cfg, self.progress.emit)
                results = update_changed_flags(results)
                self.tag_map = load_tag_map(results, self._report_tags)
        except OperationCancelled:
            self.cancelled = True
            results = []
        except Exception:
            logging.exception("파일 스캔 실패: %s (%s)", self._root, self._mode)
            results = []

        self.finished.emit(results)

    def _report_tags(self, count: int, total: int) -> None:
        if count % 100 == 0 or count == total:   # UI 이벤트가 쌓이지 않도록 간격을 둠
            self.tag_progress.emit(count, total)
