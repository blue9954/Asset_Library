"""
core/fbx_batch_runner.py — FBX 파일 배치 썸네일 생성 (Blender GUI 캡처)
"""
from __future__ import annotations

from pathlib import Path

from .config import AppConfig
from .fbx_scanner import FBXFileInfo
from .fbx_thumb import generate_thumbnail
from .thumbnail_worker import ThumbnailWorker


class FBXThumbnailWorker(ThumbnailWorker):
    def __init__(
        self,
        infos:        list[FBXFileInfo],
        blender_exe:  Path | None,
        cfg:          AppConfig,
        changed_only: bool = True,
        capture_wait: float | None = None,
        parent=None,
    ):
        super().__init__(infos, cfg, changed_only, parent)
        self._blender_exe = blender_exe
        self._load_wait   = float(cfg.blend_load_wait if capture_wait is None else capture_wait)

    def _precheck(self) -> str | None:
        if not self._blender_exe or not self._blender_exe.exists():
            return "Blender 실행 파일을 찾을 수 없습니다."
        return None

    def _generate(self, info: FBXFileInfo, output_path: Path) -> str | None:
        ok = generate_thumbnail(
            fbx_path    = info.fbx_path,
            output_path = output_path,
            blender_exe = self._blender_exe,
            resolution  = self._cfg.thumbnail_resolution,
            load_wait   = self._load_wait,
        )
        return None if ok else "Blender 렌더링 실패"
