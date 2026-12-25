"""
core/jpg_scanner.py — JPG/JPEG 파일 재귀 탐색 + 메타데이터 수집
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .asset_info import AssetFileInfo, scan_assets
from .scanner import DEFAULT_EXCLUDE_DIRS

EXTENSIONS = (".jpg", ".jpeg")


@dataclass(kw_only=True)
class JPGFileInfo(AssetFileInfo):
    PATH_FIELD = "jpg_path"
    FILE_TYPE  = "JPG"

    jpg_path: Path


def scan_jpg_files(
    root: Path,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    progress_callback=None,
) -> list[JPGFileInfo]:
    """root 하위의 JPG/JPEG 파일 목록을 경로순으로 반환합니다."""
    return scan_assets(root, JPGFileInfo, EXTENSIONS, exclude_dirs, progress_callback)
