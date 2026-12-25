"""
core/hip_scanner.py — Houdini .hip/.hipnc/.hiplc 파일 재귀 탐색 + 메타데이터 수집
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .asset_info import AssetFileInfo, scan_assets
from .scanner import DEFAULT_EXCLUDE_DIRS

EXTENSIONS = (".hip", ".hipnc", ".hiplc")


@dataclass(kw_only=True)
class HIPFileInfo(AssetFileInfo):
    PATH_FIELD = "hip_path"
    FILE_TYPE  = "HIP"

    hip_path: Path


def scan_hip_files(
    root: Path,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    progress_callback=None,
) -> list[HIPFileInfo]:
    """root 하위의 Houdini .hip/.hipnc/.hiplc 파일 목록을 경로순으로 반환합니다."""
    return scan_assets(root, HIPFileInfo, EXTENSIONS, exclude_dirs, progress_callback)
