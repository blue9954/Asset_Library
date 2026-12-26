"""
core/thumbnail_worker.py — 파일을 하나씩 처리하는 썸네일 배치의 공통 QThread

하위 클래스는 _generate() 만 구현하면 됩니다.
SBS / SPP 는 multiprocessing 파이프라인이 달라 전용 러너를 사용합니다.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .asset_info import AssetFileInfo, select_targets
from .config import AppConfig
from .hasher import save_hash
from .sidecar import preview_path_for
from .writable import make_writable


class ThumbnailStatus(Enum):
    OK      = auto()
    SKIPPED = auto()
    FAILED  = auto()


_TAGS = {
    ThumbnailStatus.OK:      "OK",
    ThumbnailStatus.SKIPPED: "SKIP",
    ThumbnailStatus.FAILED:  "FAIL",
}


@dataclass
class ThumbnailResult:
    info:           AssetFileInfo
    status:         ThumbnailStatus
    thumbnail_path: Path | None = None
    error_msg:      str  | None = None
    elapsed_ms:     int         = 0

    @property
    def is_success(self) -> bool:
        return self.status == ThumbnailStatus.OK

    @property
    def tag(self) -> str:
        return _TAGS[self.status]


@dataclass
class ThumbnailSummary:
    results:         list[ThumbnailResult]
    elapsed_seconds: float

    def _count(self, status: ThumbnailStatus) -> int:
        return sum(1 for r in self.results if r.status == status)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def success(self) -> int:
        return self._count(ThumbnailStatus.OK)

    @property
    def skipped(self) -> int:
        return self._count(ThumbnailStatus.SKIPPED)

    @property
    def failed(self) -> int:
        return self._count(ThumbnailStatus.FAILED)


class ThumbnailWorker(QThread):
    """
    Signals
    -------
    progress_updated(current, total, filename)
    file_completed(ThumbnailResult)
    batch_finished(ThumbnailSummary)
    """
    progress_updated = Signal(int, int, str)
    file_completed   = Signal(object)
    batch_finished   = Signal(object)

    def __init__(
        self,
        infos:        list[AssetFileInfo],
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

    # ── 하위 클래스 확장 지점 ─────────────────────────────────────────────────

    def _precheck(self) -> str | None:
        """배치 전체를 실행할 수 없으면 오류 메시지를 반환합니다."""
        return None

    def _generate(self, info: AssetFileInfo, output_path: Path) -> str | None:
        """썸네일을 output_path 에 저장합니다. 실패 시 오류 메시지를 반환합니다."""
        raise NotImplementedError

    # ── 실행 ──────────────────────────────────────────────────────────────────

    def run(self) -> None:
        t_start = time.monotonic()
        results: list[ThumbnailResult] = []

        error = self._precheck()
        if error:
            results = [
                ThumbnailResult(info=i, status=ThumbnailStatus.FAILED, error_msg=error)
                for i in self._infos
            ]
        else:
            targets = select_targets(self._infos, self._changed_only)
            for idx, info in enumerate(targets, start=1):
                if self._cancelled:
                    break
                self.progress_updated.emit(idx, len(targets), info.sbs_path.name)
                t0     = time.monotonic()
                result = self._process_one(info)
                result.elapsed_ms = int((time.monotonic() - t0) * 1000)
                results.append(result)
                self.file_completed.emit(result)

            # 대상이 아니었거나 취소로 처리되지 않은 파일
            processed = {r.info.sbs_path for r in results}
            results += [
                ThumbnailResult(info=i, status=ThumbnailStatus.SKIPPED)
                for i in self._infos if i.sbs_path not in processed
            ]

        self.batch_finished.emit(ThumbnailSummary(
            results         = results,
            elapsed_seconds = time.monotonic() - t_start,
        ))

    def _process_one(self, info: AssetFileInfo) -> ThumbnailResult:
        thumb_path = preview_path_for(info.sbs_path)
        make_writable(thumb_path)
        try:
            error = self._generate(info, thumb_path)
        except Exception as exc:  # 파일 하나의 오류로 배치 전체가 멈추지 않도록 함
            error = f"{type(exc).__name__}: {exc}"
        if error:
            return ThumbnailResult(info=info, status=ThumbnailStatus.FAILED, error_msg=error)

        try:
            save_hash(info)
        except OSError:
            pass   # 썸네일은 유효함 — 다음 스캔에서 변경됨으로 표시될 뿐
        return ThumbnailResult(
            info=info, status=ThumbnailStatus.OK, thumbnail_path=thumb_path,
        )
