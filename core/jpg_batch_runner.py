"""
core/jpg_batch_runner.py — JPG 파일 배치 썸네일 생성 (QThread)

ProgressDialog / MainWindow 와의 호환성:
  JPGFileResult   → result.is_success / result.tag / result.info.sbs_path
  JPGSummary      → summary.success / summary.failed / summary.elapsed_seconds
  (ProgressDialog 를 수정 없이 재사용할 수 있도록 동일 인터페이스 유지)
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from core.config import AppConfig
from core.hasher import save_hash
from core.jpg_scanner import JPGFileInfo
from core.jpg_thumb import generate_thumbnail


# ── 상태 ──────────────────────────────────────────────────────────────────────

class JPGFileStatus(Enum):
    OK      = auto()
    SKIPPED = auto()
    FAILED  = auto()


# ── 결과 데이터클래스 ──────────────────────────────────────────────────────────

@dataclass
class JPGFileResult:
    info:           JPGFileInfo
    status:         JPGFileStatus
    thumbnail_path: Path | None = None
    error_msg:      str  | None = None
    elapsed_ms:     int         = 0

    @property
    def is_success(self) -> bool:
        return self.status == JPGFileStatus.OK

    @property
    def tag(self) -> str:
        return {
            JPGFileStatus.OK:      "OK",
            JPGFileStatus.SKIPPED: "SKIP",
            JPGFileStatus.FAILED:  "FAIL",
        }[self.status]


# ── 요약 데이터클래스 ──────────────────────────────────────────────────────────

@dataclass
class JPGSummary:
    results:         list[JPGFileResult]
    elapsed_seconds: float

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def success(self) -> int:
        return sum(1 for r in self.results if r.status == JPGFileStatus.OK)

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.status == JPGFileStatus.SKIPPED)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == JPGFileStatus.FAILED)


# ── 썸네일 경로 헬퍼 ───────────────────────────────────────────────────────────

def thumbnail_path_for(jpg_path: Path) -> Path:
    return jpg_path.parent / "thumbnail" / f"{jpg_path.stem}_preview.png"


# ── 배치 러너 ─────────────────────────────────────────────────────────────────

class JPGThumbnailWorker(QThread):
    """
    JPG 파일 목록을 순서대로 처리해 썸네일을 생성합니다.

    Signals
    -------
    progress_updated(current, total, filename)
    file_completed(JPGFileResult)
    batch_finished(JPGSummary)
    """
    progress_updated = Signal(int, int, str)
    file_completed   = Signal(object)
    batch_finished   = Signal(object)

    def __init__(
        self,
        infos:        list[JPGFileInfo],
        cfg:          AppConfig,
        changed_only: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self._infos        = infos
        self._cfg          = cfg
        self._changed_only = changed_only
        self._cancelled    = False

    def cancel(self) -> None:
        self._cancelled = True

    # ── 메인 루프 ─────────────────────────────────────────────────────────────

    def run(self) -> None:
        t_start = time.monotonic()
        results: list[JPGFileResult] = []

        targets = [
            i for i in self._infos
            if not self._changed_only or i.hash_changed or not i.has_thumbnail
        ]
        total = len(targets)

        for idx, info in enumerate(targets, start=1):
            if self._cancelled:
                break
            self.progress_updated.emit(idx, total, info.jpg_path.name)

            t0     = time.monotonic()
            result = self._process_one(info)
            result.elapsed_ms = int((time.monotonic() - t0) * 1000)
            results.append(result)
            self.file_completed.emit(result)

        # 취소로 처리되지 않은 파일 → SKIPPED 로 채움
        processed = {r.info.jpg_path for r in results}
        for info in self._infos:
            if info.jpg_path not in processed:
                results.append(JPGFileResult(info=info, status=JPGFileStatus.SKIPPED))

        self.batch_finished.emit(JPGSummary(
            results         = results,
            elapsed_seconds = time.monotonic() - t_start,
        ))

    # ── 단일 파일 처리 ────────────────────────────────────────────────────────

    def _process_one(self, info: JPGFileInfo) -> JPGFileResult:
        thumb_path = thumbnail_path_for(info.jpg_path)

        ok = generate_thumbnail(
            jpg_path    = info.jpg_path,
            output_path = thumb_path,
            size        = self._cfg.thumbnail_resolution,
        )

        if not ok:
            return JPGFileResult(
                info      = info,
                status    = JPGFileStatus.FAILED,
                error_msg = "썸네일 추출 실패 (Pillow 디코딩 실패)",
            )

        try:
            save_hash(info)
        except Exception:
            pass

        return JPGFileResult(
            info           = info,
            status         = JPGFileStatus.OK,
            thumbnail_path = thumb_path,
        )
