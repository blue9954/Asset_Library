"""
core/psd_scanner.py — PSD 파일 재귀 탐색 + 메타데이터 수집
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .asset_info import AssetFileInfo, scan_assets
from .scanner import DEFAULT_EXCLUDE_DIRS

EXTENSIONS = (".psd",)


@dataclass(kw_only=True)
class PSDFileInfo(AssetFileInfo):
    PATH_FIELD = "psd_path"
    FILE_TYPE  = "PSD"

    psd_path: Path


def scan_psd_files(
    root: Path,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    progress_callback=None,
) -> list[PSDFileInfo]:
    """root 하위의 PSD 파일 목록을 경로순으로 반환합니다."""
    return scan_assets(root, PSDFileInfo, EXTENSIONS, exclude_dirs, progress_callback)
