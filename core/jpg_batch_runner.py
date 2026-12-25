"""
core/jpg_batch_runner.py — JPG 파일 배치 썸네일 생성
"""
from __future__ import annotations

from pathlib import Path

from .jpg_scanner import JPGFileInfo
from .jpg_thumb import generate_thumbnail
from .thumbnail_worker import ThumbnailWorker


class JPGThumbnailWorker(ThumbnailWorker):
    def _generate(self, info: JPGFileInfo, output_path: Path) -> str | None:
        ok = generate_thumbnail(
            jpg_path    = info.jpg_path,
            output_path = output_path,
            size        = self._cfg.thumbnail_resolution,
        )
        return None if ok else "썸네일 추출 실패 (Pillow 디코딩 실패)"
