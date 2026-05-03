"""
core/hip_batch_runner.py — HIP 파일 배치 썸네일 생성 (QThread)

ProgressDialog / MainWindow 와의 호환성:
  HIPFileResult  → result.is_success / result.tag / result.info.sbs_path
  HIPSummary     → summary.success / summary.failed / summary.elapsed_seconds
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from core.config import AppConfig
from core.hasher import save_hash
from core.hip_scanner import HIPFileInfo
from core.hip_thumb import generate_thumbnail


# ── 상태 ──────────────────────────────────────────────────────────────────────

class HIPFileStatus(Enum):
    OK      = auto()
    SKIPPED = auto()
    FAILED  = auto()


# ── 결과 데이터클래스 ──────────────────────────────────────────────────────────

@dataclass
class HIPFileResult:
    info:           HIPFileInfo
    status:         HIPFileStatus
    thumbnail_path: Path | None = None
    error_msg:      str  | None = None
    elapsed_ms:     int         = 0

    @property
    def is_success(self) -> bool:
        return self.status == HIPFileStatus.OK

    @property
    def tag(self) -> str:
        return {
            HIPFileStatus.OK:      "OK",
            HIPFileStatus.SKIPPED: "SKIP",
            HIPFileStatus.FAILED:  "FAIL",
        }[self.status]


# ── 요약 데이터클래스 ──────────────────────────────────────────────────────────

@dataclass
class HIPSummary:
    results:         list[HIPFileResult]
    elapsed_seconds: float

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def success(self) -> int:
        return sum(1 for r in self.results if r.status == HIPFileStatus.OK)

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.status == HIPFileStatus.SKIPPED)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == HIPFileStatus.FAILED)


# ── 썸네일 경로 헬퍼 ───────────────────────────────────────────────────────────

def thumbnail_path_for(hip_path: Path) -> Path:
    return hip_path.parent / "thumbnail" / f"{hip_path.stem}_preview.png"


# ── 배치 러너 ─────────────────────────────────────────────────────────────────

class HIPThumbnailWorker(QThread):
    """
    HIP 파일 목록을 순서대로 처리해 Houdini GUI 자동조종으로 썸네일을 생성합니다.

    Signals
    -------
    progress_updated(current, total, filename)
    file_completed(HIPFileResult)
    batch_finished(HIPSummary)
    """
    progress_updated = Signal(int, int, str)
    file_completed   = Signal(object)
    batch_finished   = Signal(object)

    def __init__(
        self,
        infos:        list[HIPFileInfo],
        houdini_exe:  Path | None,
        cfg:          AppConfig,
        changed_only: bool = True,
        capture_wait: float | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._infos        = infos
        self._houdini_exe  = houdini_exe
        self._cfg          = cfg
        self._changed_only = changed_only
        self._capture_wait = capture_wait
        self._cancelled    = False

    def cancel(self) -> None:
        self._cancelled = True

    # ── 메인 루프 ─────────────────────────────────────────────────────────────

    def run(self) -> None:
        t_start = time.monotonic()
        results: list[HIPFileResult] = []

        if not self._houdini_exe or not self._houdini_exe.exists():
            for info in self._infos:
                results.append(HIPFileResult(
                    info      = info,
                    status    = HIPFileStatus.FAILED,
                    error_msg = "Houdini 실행 파일을 찾을 수 없습니다.",
                ))
            self.batch_finished.emit(HIPSummary(
                results         = results,
                elapsed_seconds = time.monotonic() - t_start,
            ))
            return

        targets = [
            i for i in self._infos
            if not self._changed_only or i.hash_changed or not i.has_thumbnail
        ]
        total = len(targets)

        for idx, info in enumerate(targets, start=1):
            if self._cancelled:
                break
            self.progress_updated.emit(idx, total, info.hip_path.name)

            t0     = time.monotonic()
            result = self._process_one(info)
            result.elapsed_ms = int((time.monotonic() - t0) * 1000)
            results.append(result)
            self.file_completed.emit(result)

        # 취소로 처리되지 않은 파일 → SKIPPED
        processed = {r.info.hip_path for r in results}
        for info in self._infos:
            if info.hip_path not in processed:
                results.append(HIPFileResult(info=info, status=HIPFileStatus.SKIPPED))

        self.batch_finished.emit(HIPSummary(
            results         = results,
            elapsed_seconds = time.monotonic() - t_start,
        ))

    # ── 단일 파일 처리 ────────────────────────────────────────────────────────

    def _process_one(self, info: HIPFileInfo) -> HIPFileResult:
        thumb_path = thumbnail_path_for(info.hip_path)

        ok = generate_thumbnail(
            hip_path     = info.hip_path,
            output_path  = thumb_path,
            houdini_exe  = self._houdini_exe,
            resolution   = self._cfg.thumbnail_resolution,
            load_wait    = float(self._capture_wait) if self._capture_wait is not None else float(getattr(self._cfg, "hip_load_wait", 60)),
        )

        if not ok:
            return HIPFileResult(
                info      = info,
                status    = HIPFileStatus.FAILED,
                error_msg = "Houdini 렌더링 실패",
            )

        try:
            save_hash(info)
        except Exception:
            pass

        return HIPFileResult(
            info           = info,
            status         = HIPFileStatus.OK,
            thumbnail_path = thumb_path,
        )
