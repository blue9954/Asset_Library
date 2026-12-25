"""
core/fbx_scanner.py — FBX 파일 재귀 탐색 + 메타데이터 수집
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .asset_info import AssetFileInfo, scan_assets
from .scanner import DEFAULT_EXCLUDE_DIRS

EXTENSIONS = (".fbx",)


@dataclass(kw_only=True)
class FBXFileInfo(AssetFileInfo):
    PATH_FIELD = "fbx_path"
    FILE_TYPE  = "FBX"

    fbx_path: Path


def scan_fbx_files(
    root: Path,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    progress_callback=None,
) -> list[FBXFileInfo]:
    """root 하위의 FBX 파일 목록을 경로순으로 반환합니다."""
    return scan_assets(root, FBXFileInfo, EXTENSIONS, exclude_dirs, progress_callback)
