"""
core/scanner.py — SBS / SBSAR 파일 재귀 탐색 + 메타데이터 수집
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .cancellation import check_cancelled
from .sidecar import hash_path_for, migrate_legacy_sidecars, preview_path_for

# 기본 제외 폴더명
DEFAULT_EXCLUDE_DIRS: frozenset[str] = frozenset({
    ".autosave", "dependencies", "__pycache__", ".git", ".venv", "venv",
})


@dataclass
class SBSFileInfo:
    sbs_path: Path
    sbsar_path: Path | None       # 동일 위치에 .sbsar 가 있으면 채워짐
    thumbnail_path: Path | None   # _preview.png 가 있으면 채워짐
    hash_path: Path               # .sha256 경로 (존재 여부 무관)
    file_size: int                # bytes
    modified_at: datetime
    hash_changed: bool = False    # hasher 가 채워 넣음
    rating:       int  = 0        # 별점 0–5 (rater 모듈)

    @property
    def stem(self) -> str:
        return self.sbs_path.stem

    @property
    def folder_name(self) -> str:
        return self.sbs_path.parent.name

    @property
    def has_thumbnail(self) -> bool:
        return self.thumbnail_path is not None and self.thumbnail_path.exists()

    @property
    def has_sbsar(self) -> bool:
        return self.sbsar_path is not None and self.sbsar_path.exists()

    @property
    def file_type(self) -> str:
        return "SBS"


def _is_excluded(path: Path, exclude_dirs: frozenset[str]) -> bool:
    """파일명이 '.'으로 시작하거나(.sbs, ._a.psd 등) 경로의 어느 부분이라도 제외 폴더명이면 True."""
    return path.name.startswith(".") or any(part in exclude_dirs for part in path.parts)


def iter_paths(root: Path) -> Iterator[Path]:
    """
    root 하위의 모든 경로. 항목마다 취소 여부를 확인합니다.

    rglob("*.sbs") 처럼 걸러서 찾으면 맞는 파일이 나올 때까지 취소할 수 없으므로,
    확장자는 호출하는 쪽에서 거릅니다.
    """
    for path in root.rglob("*"):
        check_cancelled()
        yield path


def _thumbnail_path(sbs_path: Path, sbsar_output_dir: Path | None = None) -> Path | None:
    """thumbnail/ 서브폴더의 _preview.png 후보 경로를 반환. 존재하지 않으면 None."""
    candidate = preview_path_for(sbs_path)
    return candidate if candidate.exists() else None


def _sbsar_path(sbs_path: Path, sbsar_output_dir: Path | None = None) -> Path | None:
    """동일 stem 의 .sbsar 경로를 반환. 존재하지 않으면 None."""
    base = sbsar_output_dir if sbsar_output_dir else sbs_path.parent
    candidate = base / f"{sbs_path.stem}.sbsar"
    return candidate if candidate.exists() else None


def scan_sbs_files(
    root: Path,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    sbsar_output_dir: Path | None = None,
    progress_callback=None,
) -> list[SBSFileInfo]:
    """
    root 하위의 모든 .sbs 파일을 재귀 탐색하여 SBSFileInfo 목록을 반환합니다.

    Parameters
    ----------
    root : Path
        탐색 시작 폴더
    exclude_dirs : frozenset[str]
        무시할 폴더명 집합
    sbsar_output_dir : Path | None
        SBSAR / 썸네일 출력 폴더 (None = sbs 파일과 동일 폴더)

    Returns
    -------
    list[SBSFileInfo]
        sbs_path 기준 알파벳 정렬
    """
    results: list[SBSFileInfo] = []

    sbs_paths = sorted(
        p for p in iter_paths(root)
        if p.suffix.lower() == ".sbs" and not _is_excluded(p, exclude_dirs)
    )
    for sbs_path in sbs_paths:
        check_cancelled()
        migrate_legacy_sidecars(sbs_path)

        stat = sbs_path.stat()
        from .rater import get_rating
        info = SBSFileInfo(
            sbs_path      = sbs_path,
            sbsar_path    = _sbsar_path(sbs_path, sbsar_output_dir),
            thumbnail_path= _thumbnail_path(sbs_path, sbsar_output_dir),
            hash_path     = hash_path_for(sbs_path),
            file_size     = stat.st_size,
            modified_at   = datetime.fromtimestamp(stat.st_mtime),
            rating        = get_rating(sbs_path),
        )
        results.append(info)
        if progress_callback:
            progress_callback(len(results), sbs_path.name)

    return results


def scan_sbsar_files(
    root: Path,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
) -> list[Path]:
    """root 하위의 모든 .sbsar 경로 목록을 반환합니다."""
    return sorted(
        p for p in root.rglob("*.sbsar")
        if not _is_excluded(p, exclude_dirs)
    )
