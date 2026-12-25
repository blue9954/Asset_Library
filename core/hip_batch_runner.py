"""
core/hip_batch_runner.py — HIP 파일 배치 썸네일 생성 (Houdini GUI 캡처)
"""
from __future__ import annotations

from pathlib import Path

from .config import AppConfig
from .hip_scanner import HIPFileInfo
from .hip_thumb import generate_thumbnail
from .thumbnail_worker import ThumbnailWorker


class HIPThumbnailWorker(ThumbnailWorker):
    def __init__(
        self,
        infos:        list[HIPFileInfo],
        houdini_exe:  Path | None,
        cfg:          AppConfig,
        changed_only: bool = True,
        capture_wait: float | None = None,
        parent=None,
    ):
        super().__init__(infos, cfg, changed_only, parent)
        self._houdini_exe = houdini_exe
        self._load_wait   = float(cfg.hip_load_wait if capture_wait is None else capture_wait)

    def _precheck(self) -> str | None:
        if not self._houdini_exe or not self._houdini_exe.exists():
            return "Houdini 실행 파일을 찾을 수 없습니다."
        return None

    def _generate(self, info: HIPFileInfo, output_path: Path) -> str | None:
        ok = generate_thumbnail(
            hip_path    = info.hip_path,
            output_path = output_path,
            houdini_exe = self._houdini_exe,
            resolution  = self._cfg.thumbnail_resolution,
            load_wait   = self._load_wait,
        )
        return None if ok else "Houdini 렌더링 실패"
