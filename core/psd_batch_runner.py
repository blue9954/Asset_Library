"""
core/psd_batch_runner.py — PSD 파일 배치 썸네일 생성 (QThread)

ProgressDialog / MainWindow 와의 호환성:
  PSDFileResult   → result.is_success / result.tag / result.info.sbs_path
  PSDSummary      → summary.success / summary.failed / summary.elapsed_seconds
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
from core.psd_scanner import PSDFileInfo
from core.psd_thumb import generate_thumbnail


# ── 상태 ──────────────────────────────────────────────────────────────────────

class PSDFileStatus(Enum):
    OK      = auto()
    SKIPPED = auto()
    FAILED  = auto()


# ── 결과 데이터클래스 ──────────────────────────────────────────────────────────

@dataclass
class PSDFileResult:
    info:           PSDFileInfo
    status:         PSDFileStatus
    thumbnail_path: Path | None = None
    error_msg:      str  | None = None
    elapsed_ms:     int         = 0

    @property
    def is_success(self) -> bool:
        return self.status == PSDFileStatus.OK

    @property
    def tag(self) -> str:
        return {
            PSDFileStatus.OK:      "OK",
            PSDFileStatus.SKIPPED: "SKIP",
            PSDFileStatus.FAILED:  "FAIL",
        }[self.status]


# ── 요약 데이터클래스 ──────────────────────────────────────────────────────────

@dataclass
class PSDSummary:
    results:         list[PSDFileResult]
    elapsed_seconds: float

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def success(self) -> int:
        return sum(1 for r in self.results if r.status == PSDFileStatus.OK)

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.status == PSDFileStatus.SKIPPED)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == PSDFileStatus.FAILED)


# ── 썸네일 경로 헬퍼 ───────────────────────────────────────────────────────────

def thumbnail_path_for(psd_path: Path) -> Path:
    return psd_path.parent / "thumbnail" / f"{psd_path.stem}_preview.png"


# ── 배치 러너 ─────────────────────────────────────────────────────────────────

class PSDThumbnailWorker(QThread):
    """
    PSD 파일 목록을 순서대로 처리해 썸네일을 생성합니다.
    psd-tools (있으면) → Pillow fallback 3단계 전략을 사용합니다.

    Signals
    -------
    progress_updated(current, total, filename)
    file_completed(PSDFileResult)
    batch_finished(PSDSummary)
    """
    progress_updated = Signal(int, int, str)
    file_completed   = Signal(object)
    batch_finished   = Signal(object)

    def __init__(
        self,
        infos:        list[PSDFileInfo],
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
        results: list[PSDFileResult] = []

        targets = [
            i for i in self._infos
            if not self._changed_only or i.hash_changed or not i.has_thumbnail
        ]
        total = len(targets)

        for idx, info in enumerate(targets, start=1):
            if self._cancelled:
                break
            self.progress_updated.emit(idx, total, info.psd_path.name)

            t0     = time.monotonic()
            result = self._process_one(info)
            result.elapsed_ms = int((time.monotonic() - t0) * 1000)
            results.append(result)
            self.file_completed.emit(result)

        # 취소로 처리되지 않은 파일 → SKIPPED 로 채움
        processed = {r.info.psd_path for r in results}
        for info in self._infos:
            if info.psd_path not in processed:
                results.append(PSDFileResult(info=info, status=PSDFileStatus.SKIPPED))

        self.batch_finished.emit(PSDSummary(
            results         = results,
            elapsed_seconds = time.monotonic() - t_start,
        ))

    # ── 단일 파일 처리 ────────────────────────────────────────────────────────

    def _process_one(self, info: PSDFileInfo) -> PSDFileResult:
        thumb_path = thumbnail_path_for(info.psd_path)

        ok = generate_thumbnail(
            psd_path    = info.psd_path,
            output_path = thumb_path,
            size        = self._cfg.thumbnail_resolution,
        )

        if not ok:
            return PSDFileResult(
                info      = info,
                status    = PSDFileStatus.FAILED,
                error_msg = "썸네일 추출 실패 (임베디드 없음, psd-tools/Pillow 실패)",
            )

        try:
            save_hash(info)
        except Exception:
            pass

        return PSDFileResult(
            info           = info,
            status         = PSDFileStatus.OK,
            thumbnail_path = thumb_path,
        )
