"""
core/blender_scanner.py — Blender .blend 파일 재귀 탐색 + 메타데이터 수집

BlenderFileInfo 는 SBSFileInfo / SPPFileInfo 와 duck-typing 호환을 위해
sbs_path, sbsar_path, has_sbsar, file_type 프로퍼티를 제공합니다.
ThumbnailCard / ThumbnailGridPanel 을 수정 없이 재사용하기 위함입니다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .scanner import DEFAULT_EXCLUDE_DIRS, _migrate_to_thumb_dir, _thumb_dir


@dataclass
class BlenderFileInfo:
    blend_path:     Path
    thumbnail_path: Path | None    # _preview.png 존재 시
    hash_path:      Path           # <stem>.sha256 경로 (존재 여부 무관)
    file_size:      int
    modified_at:    datetime
    hash_changed:   bool = False
    rating:         int  = 0

    # ── SBSFileInfo duck-typing 호환 프로퍼티 ─────────────────

    @property
    def sbs_path(self) -> Path:
        """ThumbnailCard / hasher / tagger 호환 alias → blend_path."""
        return self.blend_path

    @property
    def stem(self) -> str:
        return self.blend_path.stem

    @property
    def folder_name(self) -> str:
        return self.blend_path.parent.name

    @property
    def has_thumbnail(self) -> bool:
        return self.thumbnail_path is not None and self.thumbnail_path.exists()

    @property
    def has_sbsar(self) -> bool:
        return False

    @property
    def sbsar_path(self) -> Path | None:
        return None

    @property
    def file_type(self) -> str:
        return "BLEND"


def _is_excluded(path: Path, exclude_dirs: frozenset[str]) -> bool:
    return any(part in exclude_dirs for part in path.parts)


def _thumbnail_path(blend_path: Path) -> Path | None:
    candidate = _thumb_dir(blend_path) / f"{blend_path.stem}_preview.png"
    return candidate if candidate.exists() else None


def scan_blend_files(
    root: Path,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    progress_callback=None,
) -> list[BlenderFileInfo]:
    """
    root 하위의 모든 .blend 파일을 재귀 탐색하여 BlenderFileInfo 목록을 반환합니다.

    Parameters
    ----------
    root : Path
        탐색 시작 폴더
    exclude_dirs : frozenset[str]
        무시할 폴더명 집합
    progress_callback : callable(count, filename) | None
        파일 발견 시마다 호출되는 콜백

    Returns
    -------
    list[BlenderFileInfo]
        blend_path 기준 알파벳 정렬
    """
    results: list[BlenderFileInfo] = []

    for blend_path in sorted(root.rglob("*.blend")):
        if _is_excluded(blend_path, exclude_dirs):
            continue

        _migrate_to_thumb_dir(blend_path)

        stat = blend_path.stat()
        from .rater import get_rating
        info = BlenderFileInfo(
            blend_path     = blend_path,
            thumbnail_path = _thumbnail_path(blend_path),
            hash_path      = _thumb_dir(blend_path) / f"{blend_path.stem}.sha256",
            file_size      = stat.st_size,
            modified_at    = datetime.fromtimestamp(stat.st_mtime),
            rating         = get_rating(blend_path),
        )
        results.append(info)
        if progress_callback:
            progress_callback(len(results), blend_path.name)

    return results
