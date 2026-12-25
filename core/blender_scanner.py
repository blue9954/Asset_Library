"""
core/blender_scanner.py — Blender .blend 파일 재귀 탐색 + 메타데이터 수집
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .asset_info import AssetFileInfo, scan_assets
from .scanner import DEFAULT_EXCLUDE_DIRS

EXTENSIONS = (".blend",)


@dataclass(kw_only=True)
class BlenderFileInfo(AssetFileInfo):
    PATH_FIELD = "blend_path"
    FILE_TYPE  = "BLEND"

    blend_path: Path


def scan_blend_files(
    root: Path,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    progress_callback=None,
) -> list[BlenderFileInfo]:
    """root 하위의 Blender .blend 파일 목록을 경로순으로 반환합니다."""
    return scan_assets(root, BlenderFileInfo, EXTENSIONS, exclude_dirs, progress_callback)
