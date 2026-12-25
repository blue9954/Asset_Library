"""
core/scanner.py — SBS / SBSAR 파일 재귀 탐색 + 메타데이터 수집
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

# 기본 제외 폴더명
DEFAULT_EXCLUDE_DIRS: frozenset[str] = frozenset({
    ".autosave", "dependencies", "__pycache__", ".git", ".venv", "venv",
})

# 썸네일 / 해시 / 태그 파일이 저장되는 서브폴더 이름
THUMB_SUBDIR = "thumbnail"


def _thumb_dir(source_path: Path) -> Path:
    """source_path 기준 thumbnail 서브폴더 경로."""
    return source_path.parent / THUMB_SUBDIR


def preview_path_for(source_path: Path) -> Path:
    """
    source_path 의 썸네일 저장 경로 (존재 여부 무관).

    SPP 는 같은 이름의 SBS 와 충돌하지 않도록 확장자를 포함한 이름을 사용합니다.
    """
    suffix = ".spp_preview.png" if source_path.suffix.lower() == ".spp" else "_preview.png"
    return _thumb_dir(source_path) / f"{source_path.stem}{suffix}"


def _migrate_to_thumb_dir(source_path: Path) -> None:
    """
    이전 버전에서 source_path 옆에 저장되던 해시/썸네일/태그 파일을
    thumbnail/ 서브폴더로 이동합니다. 이미 이동된 파일은 건너뜁니다.
    """
    parent    = source_path.parent
    stem      = source_path.stem
    thumb_dir = parent / THUMB_SUBDIR

    old_candidates = [
        parent / f"{stem}_preview.png",
        parent / f"{stem}.sha256",
        parent / f"{stem}.tags",
    ]
    if not any(f.exists() for f in old_candidates):
        return

    thumb_dir.mkdir(exist_ok=True)
    for old in old_candidates:
        new = thumb_dir / old.name
        if old.exists() and not new.exists():
            try:
                old.rename(new)
            except OSError:
                pass


@dataclass
class SBSFileInfo:
    sbs_path: Path
    sbsar_path: Path | None       # 동일 위치에 .sbsar 가 있으면 채워짐
    thumbnail_path: Path | None   # _preview.png 가 있으면 채워짐
    hash_path: Path               # <stem>.sha256 경로 (존재 여부 무관)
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
    """경로의 어느 부분이라도 제외 폴더명이면 True."""
    return any(part in exclude_dirs for part in path.parts)


def _thumbnail_path(sbs_path: Path, sbsar_output_dir: Path | None = None) -> Path | None:
    """thumbnail/ 서브폴더의 _preview.png 후보 경로를 반환. 존재하지 않으면 None."""
    candidate = _thumb_dir(sbs_path) / f"{sbs_path.stem}_preview.png"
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

    for sbs_path in sorted(root.rglob("*.sbs")):
        if _is_excluded(sbs_path, exclude_dirs):
            continue

        _migrate_to_thumb_dir(sbs_path)

        stat = sbs_path.stat()
        from .rater import get_rating
        info = SBSFileInfo(
            sbs_path      = sbs_path,
            sbsar_path    = _sbsar_path(sbs_path, sbsar_output_dir),
            thumbnail_path= _thumbnail_path(sbs_path, sbsar_output_dir),
            hash_path     = _thumb_dir(sbs_path) / f"{sbs_path.stem}.sha256",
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
