"""
core/blend_batch_runner.py — Blender .blend 파일 배치 썸네일 생성 (QThread)

ProgressDialog / MainWindow 와의 호환성:
  BlendFileResult  → result.is_success / result.tag / result.info.sbs_path / result.error_msg
  BlendBatchSummary → summary.success / summary.failed / summary.elapsed_seconds
  (ProgressDialog 를 수정 없이 재사용할 수 있도록 동일 인터페이스 유지)
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from core.blend_screenshot import capture_blend_thumbnail
from core.blender_scanner import BlenderFileInfo
from core.config import AppConfig
from core.hasher import save_hash
from core.image_validator import ImageQuality, validate_and_remove


# ── 상태 ─────────────────────────────────────────────────────────────────────

class BlendFileStatus(Enum):
    OK      = auto()
    SKIPPED = auto()
    FAILED  = auto()


# ── 결과 데이터클래스 ─────────────────────────────────────────────────────────

@dataclass
class BlendFileResult:
    info:           BlenderFileInfo
    status:         BlendFileStatus
    thumbnail_path: Path | None = None
    error_msg:      str  | None = None
    elapsed_ms:     int         = 0

    @property
    def is_success(self) -> bool:
        return self.status == BlendFileStatus.OK

    @property
    def tag(self) -> str:
        return {
            BlendFileStatus.OK:      "OK",
            BlendFileStatus.SKIPPED: "SKIP",
            BlendFileStatus.FAILED:  "FAIL",
        }[self.status]


# ── 요약 데이터클래스 ─────────────────────────────────────────────────────────

@dataclass
class BlendBatchSummary:
    results:         list[BlendFileResult]
    elapsed_seconds: float

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def success(self) -> int:
        return sum(1 for r in self.results if r.status == BlendFileStatus.OK)

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.status == BlendFileStatus.SKIPPED)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if r.status == BlendFileStatus.FAILED)


# ── 썸네일 경로 헬퍼 ──────────────────────────────────────────────────────────

def thumbnail_path_for(blend_path: Path) -> Path:
    return blend_path.parent / "thumbnail" / f"{blend_path.stem}_preview.png"


# ── 배치 러너 ─────────────────────────────────────────────────────────────────

class BlendBatchRunner(QThread):
    """
    Blender .blend 파일 목록을 순서대로 처리해 썸네일을 생성합니다.

    Signals
    -------
    progress_updated(current, total, filename)
    file_completed(BlendFileResult)
    batch_finished(BlendBatchSummary)
    """
    progress_updated = Signal(int, int, str)
    file_completed   = Signal(object)
    batch_finished   = Signal(object)

    def __init__(
        self,
        infos:        list[BlenderFileInfo],
        blender_exe:  Path | None,
        cfg:          AppConfig,
        changed_only: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self._infos        = infos
        self._blender_exe  = blender_exe
        self._cfg          = cfg
        self._changed_only = changed_only
        self._cancelled    = False

    def cancel(self) -> None:
        self._cancelled = True

    # ── 메인 루프 ─────────────────────────────────────────────────────────────

    def run(self) -> None:
        t_start = time.monotonic()
        results: list[BlendFileResult] = []

        targets = [
            i for i in self._infos
            if not self._changed_only or i.hash_changed or not i.has_thumbnail
        ]
        total = len(targets)

        for idx, info in enumerate(targets, start=1):
            if self._cancelled:
                break
            self.progress_updated.emit(idx, total, info.blend_path.name)

            t0     = time.monotonic()
            result = self._process_one(info)
            result.elapsed_ms = int((time.monotonic() - t0) * 1000)
            results.append(result)
            self.file_completed.emit(result)

        # 취소로 처리되지 않은 파일 → SKIPPED 로 채움
        processed = {r.info.blend_path for r in results}
        for info in self._infos:
            if info.blend_path not in processed:
                results.append(BlendFileResult(info=info, status=BlendFileStatus.SKIPPED))

        self.batch_finished.emit(BlendBatchSummary(
            results=results,
            elapsed_seconds=time.monotonic() - t_start,
        ))

    # ── 단일 파일 처리 ────────────────────────────────────────────────────────

    def _process_one(self, info: BlenderFileInfo) -> BlendFileResult:
        thumb_path = thumbnail_path_for(info.blend_path)
        load_wait  = float(getattr(self._cfg, "blend_load_wait", 20))

        ok = capture_blend_thumbnail(
            blend_path     = info.blend_path,
            output_path    = thumb_path,
            blender_exe    = self._blender_exe,
            resolution     = self._cfg.thumbnail_resolution,
            load_wait      = load_wait,
            window_timeout = float(self._cfg.render_timeout),
        )

        if not ok:
            return BlendFileResult(
                info      = info,
                status    = BlendFileStatus.FAILED,
                error_msg = "Windows Explorer 썸네일 추출 실패",
            )

        # 불량 이미지(흑/백/단색) 검사
        if self._cfg.validate_images:
            quality = validate_and_remove(thumb_path)
            if quality != ImageQuality.OK:
                return BlendFileResult(
                    info      = info,
                    status    = BlendFileStatus.FAILED,
                    error_msg = f"불량 이미지 제거됨 ({quality.name})",
                )

        # 해시 저장 (duck-typing: BlenderFileInfo.sbs_path → blend_path)
        try:
            save_hash(info)
        except Exception:
            pass

        return BlendFileResult(
            info           = info,
            status         = BlendFileStatus.OK,
            thumbnail_path = thumb_path,
        )
