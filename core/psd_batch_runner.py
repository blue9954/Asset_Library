"""
core/psd_batch_runner.py — PSD 파일 배치 썸네일 생성
"""
from __future__ import annotations

from pathlib import Path

from .psd_scanner import PSDFileInfo
from .psd_thumb import generate_thumbnail
from .thumbnail_worker import ThumbnailWorker


class PSDThumbnailWorker(ThumbnailWorker):
    def _generate(self, info: PSDFileInfo, output_path: Path) -> str | None:
        ok = generate_thumbnail(
            psd_path    = info.psd_path,
            output_path = output_path,
            size        = self._cfg.thumbnail_resolution,
        )
        return None if ok else "썸네일 추출 실패 (임베디드 없음, psd-tools/Pillow 실패)"
