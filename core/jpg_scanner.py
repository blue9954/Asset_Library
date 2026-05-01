"""
core/jpg_scanner.py — JPG/JPEG 파일 재귀 탐색 + 메타데이터 수집

JPGFileInfo 는 SBSFileInfo / PSDFileInfo 와 duck-typing 호환을 위해
sbs_path, sbsar_path, has_sbsar, file_type 프로퍼티를 제공합니다.
ThumbnailCard / ThumbnailGridPanel 을 수정 없이 재사용하기 위함입니다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .scanner import DEFAULT_EXCLUDE_DIRS, _migrate_to_thumb_dir, _thumb_dir


@dataclass
class JPGFileInfo:
    jpg_path:       Path
    thumbnail_path: Path | None    # _preview.png 존재 시
    hash_path:      Path           # <stem>.sha256 경로 (존재 여부 무관)
    file_size:      int
    modified_at:    datetime
    hash_changed:   bool = False
    rating:         int  = 0

    # ── SBSFileInfo duck-typing 호환 프로퍼티 ─────────────────
    @property
    def sbs_path(self) -> Path:
        """ThumbnailCard / hasher / tagger 호환 alias → jpg_path."""
        return self.jpg_path

    @property
    def stem(self) -> str:
        return self.jpg_path.stem

    @property
    def folder_name(self) -> str:
        return self.jpg_path.parent.name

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
        return "JPG"


def _is_excluded(path: Path, exclude_dirs: frozenset[str]) -> bool:
    return any(part in exclude_dirs for part in path.parts)


def _thumbnail_path(jpg_path: Path) -> Path | None:
    candidate = _thumb_dir(jpg_path) / f"{jpg_path.stem}_preview.png"
    return candidate if candidate.exists() else None


def scan_jpg_files(
    root: Path,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    progress_callback=None,
) -> list[JPGFileInfo]:
    """
    root 하위의 모든 .jpg/.jpeg 파일을 재귀 탐색하여 JPGFileInfo 목록을 반환합니다.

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
    list[JPGFileInfo]
        jpg_path 기준 알파벳 정렬
    """
    jpg_paths: list[Path] = []
    seen: set[Path] = set()
    for pattern in ("*.jpg", "*.jpeg", "*.JPG", "*.JPEG"):
        for p in root.rglob(pattern):
            resolved = p.resolve()
            if resolved not in seen and not _is_excluded(p, exclude_dirs):
                seen.add(resolved)
                jpg_paths.append(p)

    if not jpg_paths:
        return []

    results: list[JPGFileInfo] = []
    for jpg_path in jpg_paths:
        try:
            _migrate_to_thumb_dir(jpg_path)
            stat = jpg_path.stat()
            from .rater import get_rating
            info = JPGFileInfo(
                jpg_path       = jpg_path,
                thumbnail_path = _thumbnail_path(jpg_path),
                hash_path      = _thumb_dir(jpg_path) / f"{jpg_path.stem}.sha256",
                file_size      = stat.st_size,
                modified_at    = datetime.fromtimestamp(stat.st_mtime),
                rating         = get_rating(jpg_path),
            )
            results.append(info)
            if progress_callback:
                progress_callback(len(results), jpg_path.name)
        except OSError:
            continue

    results.sort(key=lambda i: i.jpg_path)
    return results
