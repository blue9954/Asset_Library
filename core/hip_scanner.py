"""
core/hip_scanner.py — Houdini .hip 파일 재귀 탐색 + 메타데이터 수집

HIPFileInfo 는 SBSFileInfo / FBXFileInfo 와 duck-typing 호환을 위해
sbs_path, sbsar_path, has_sbsar, file_type 프로퍼티를 제공합니다.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .scanner import DEFAULT_EXCLUDE_DIRS, _migrate_to_thumb_dir, _thumb_dir


@dataclass
class HIPFileInfo:
    hip_path:       Path
    thumbnail_path: Path | None    # _preview.png 존재 시
    hash_path:      Path           # <stem>.sha256 경로 (존재 여부 무관)
    file_size:      int
    modified_at:    datetime
    hash_changed:   bool = False
    rating:         int  = 0

    # ── SBSFileInfo duck-typing 호환 프로퍼티 ─────────────────
    @property
    def sbs_path(self) -> Path:
        return self.hip_path

    @property
    def stem(self) -> str:
        return self.hip_path.stem

    @property
    def folder_name(self) -> str:
        return self.hip_path.parent.name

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
        return "HIP"


def _is_excluded(path: Path, exclude_dirs: frozenset[str]) -> bool:
    return any(part in exclude_dirs for part in path.parts)


def _thumbnail_path(hip_path: Path) -> Path | None:
    candidate = _thumb_dir(hip_path) / f"{hip_path.stem}_preview.png"
    return candidate if candidate.exists() else None


def scan_hip_files(
    root: Path,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    progress_callback=None,
) -> list[HIPFileInfo]:
    """
    root 하위의 모든 .hip/.hipnc/.hiplc 파일을 재귀 탐색하여 HIPFileInfo 목록을 반환합니다.
    """
    hip_paths: list[Path] = []
    seen: set[Path] = set()
    for pattern in ("*.hip", "*.hipnc", "*.hiplc",
                    "*.HIP", "*.HIPNC", "*.HIPLC"):
        for p in root.rglob(pattern):
            resolved = p.resolve()
            if resolved not in seen and not _is_excluded(p, exclude_dirs):
                seen.add(resolved)
                hip_paths.append(p)

    if not hip_paths:
        return []

    results: list[HIPFileInfo] = []
    for hip_path in hip_paths:
        try:
            _migrate_to_thumb_dir(hip_path)
            stat = hip_path.stat()
            from .rater import get_rating
            info = HIPFileInfo(
                hip_path       = hip_path,
                thumbnail_path = _thumbnail_path(hip_path),
                hash_path      = _thumb_dir(hip_path) / f"{hip_path.stem}.sha256",
                file_size      = stat.st_size,
                modified_at    = datetime.fromtimestamp(stat.st_mtime),
                rating         = get_rating(hip_path),
            )
            results.append(info)
            if progress_callback:
                progress_callback(len(results), hip_path.name)
        except OSError:
            continue

    results.sort(key=lambda i: i.hip_path)
    return results
