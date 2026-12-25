"""
core/blend_batch_runner.py — Blender .blend 파일 배치 썸네일 생성
"""
from __future__ import annotations

from pathlib import Path

from .blend_screenshot import capture_blend_thumbnail
from .blender_scanner import BlenderFileInfo
from .config import AppConfig
from .image_validator import ImageQuality, validate_and_remove
from .thumbnail_worker import ThumbnailWorker


class BlendBatchRunner(ThumbnailWorker):
    def __init__(
        self,
        infos:        list[BlenderFileInfo],
        blender_exe:  Path | None,
        cfg:          AppConfig,
        changed_only: bool = True,
        parent=None,
    ):
        super().__init__(infos, cfg, changed_only, parent)
        self._blender_exe = blender_exe

    def _generate(self, info: BlenderFileInfo, output_path: Path) -> str | None:
        ok = capture_blend_thumbnail(
            blend_path     = info.blend_path,
            output_path    = output_path,
            blender_exe    = self._blender_exe,
            resolution     = self._cfg.thumbnail_resolution,
            load_wait      = float(self._cfg.blend_load_wait),
            window_timeout = float(self._cfg.render_timeout),
        )
        if not ok:
            return "Windows Explorer 썸네일 추출 실패"

        if self._cfg.validate_images:
            quality = validate_and_remove(output_path)
            if quality != ImageQuality.OK:
                return f"불량 이미지 제거됨 ({quality.name})"
        return None
