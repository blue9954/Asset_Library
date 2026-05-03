"""
core/fbx_batch_runner.py — FBX 파일 배치 썸네일 생성 (QThread)

ProgressDialog / MainWindow 와의 호환성:
  FBXFileResult  → result.is_success / result.tag / result.info.sbs_path
  FBXSummary     → summary.success / summary.failed / summary.elapsed_seconds
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from core.config import AppConfig
from core.fbx_scanner import FBXFileInfo
from core.fbx_thumb import generate_thumbnail
from core.hasher import save_hash


# ── 상태 ──────────────────────────────────────────────────────────────────────

class FBXFileStatus(Enum):
    OK      = auto()
    SKIPPED = auto()
    FAILED  = auto()


# ── 결과 데이터클래스 ──────────────────────────────────────────────────────────

@dataclass
class FBXFileResult:
    info:           FBXFileInfo
    status:         FBXFileStatus
    thumbnail_path: Path | None = None
    error_msg:      str  | None = None
    elapsed_ms:     int         = 0

    @property
    def is_success(self) -> bool:
        return self.status == FBXFileStatus.OK

    @property
    def tag(self) -> str:
        return {
            FBXFileStatus.OK:      "OK",
            FBXFileStatus.SKIPPED: "SKIP",
            FBXFileStatus.FAILED:  "FAIL",
        }[self.status]


# ── 요약 데이터클래스 ──────────────────────────────────────────────────────────

@dataclass
class FBXSummary:
    results:         list[FBXFileResult]
    elapsed_seconds: float

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def success(self) -> int:
        return sum(1 for r in self.results if r.status == FBXFileStatus.OK)

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.status == FBXFileStatus.SKIPPED)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == FBXFileStatus.FAILED)


# ── 썸네일 경로 헬퍼 ───────────────────────────────────────────────────────────

def thumbnail_path_for(fbx_path: Path) -> Path:
    return fbx_path.parent / "thumbnail" / f"{fbx_path.stem}_preview.png"


# ── 배치 러너 ─────────────────────────────────────────────────────────────────

class FBXThumbnailWorker(QThread):
    """
    FBX 파일 목록을 순서대로 처리해 Blender headless 렌더링으로 썸네일을 생성합니다.

    Signals
    -------
    progress_updated(current, total, filename)
    file_completed(FBXFileResult)
    batch_finished(FBXSummary)
    """
    progress_updated = Signal(int, int, str)
    file_completed   = Signal(object)
    batch_finished   = Signal(object)

    def __init__(
        self,
        infos:        list[FBXFileInfo],
        blender_exe:  Path | None,
        cfg:          AppConfig,
        changed_only: bool = True,
        capture_wait: float | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._infos        = infos
        self._blender_exe  = blender_exe
        self._cfg          = cfg
        self._changed_only = changed_only
        self._capture_wait = capture_wait
        self._cancelled    = False

    def cancel(self) -> None:
        self._cancelled = True

    # ── 메인 루프 ─────────────────────────────────────────────────────────────

    def run(self) -> None:
        t_start = time.monotonic()
        results: list[FBXFileResult] = []

        if not self._blender_exe or not self._blender_exe.exists():
            for info in self._infos:
                results.append(FBXFileResult(
                    info      = info,
                    status    = FBXFileStatus.FAILED,
                    error_msg = "Blender 실행 파일을 찾을 수 없습니다.",
                ))
            self.batch_finished.emit(FBXSummary(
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
            self.progress_updated.emit(idx, total, info.fbx_path.name)

            t0     = time.monotonic()
            result = self._process_one(info)
            result.elapsed_ms = int((time.monotonic() - t0) * 1000)
            results.append(result)
            self.file_completed.emit(result)

        # 취소로 처리되지 않은 파일 → SKIPPED
        processed = {r.info.fbx_path for r in results}
        for info in self._infos:
            if info.fbx_path not in processed:
                results.append(FBXFileResult(info=info, status=FBXFileStatus.SKIPPED))

        self.batch_finished.emit(FBXSummary(
            results         = results,
            elapsed_seconds = time.monotonic() - t_start,
        ))

    # ── 단일 파일 처리 ────────────────────────────────────────────────────────

    def _process_one(self, info: FBXFileInfo) -> FBXFileResult:
        thumb_path = thumbnail_path_for(info.fbx_path)

        ok = generate_thumbnail(
            fbx_path    = info.fbx_path,
            output_path = thumb_path,
            blender_exe = self._blender_exe,
            resolution  = self._cfg.thumbnail_resolution,
            load_wait   = float(self._capture_wait) if self._capture_wait is not None else float(getattr(self._cfg, "blend_load_wait", 30)),
        )

        if not ok:
            return FBXFileResult(
                info      = info,
                status    = FBXFileStatus.FAILED,
                error_msg = "Blender 렌더링 실패",
            )

        try:
            save_hash(info)
        except Exception:
            pass

        return FBXFileResult(
            info           = info,
            status         = FBXFileStatus.OK,
            thumbnail_path = thumb_path,
        )
