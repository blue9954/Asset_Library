"""
core/sp_scanner.py — SPP 파일 재귀 탐색 + 메타데이터 수집

ZIP 파싱이 필요해 scan_assets() 대신 전용 병렬 스캔을 사용합니다.
"""
from __future__ import annotations

import concurrent.futures
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .asset_info import AssetFileInfo
from .rater import get_rating
from .cancellation import OperationCancelled, check_cancelled
from .scanner import DEFAULT_EXCLUDE_DIRS, _is_excluded, iter_paths
from .sidecar import hash_path_for, migrate_legacy_sidecars, preview_path_for
from .spp_extractor import get_texture_set_names

# SPP별 텍스처 폴더 후보 이름.
_STEM_TEXTURE_DIR_SUFFIXES = ("_textures", "_Textures", " textures", " Textures")

# ZIP 파싱 병렬 스레드 수 (I/O 바운드이므로 CPU 수 이상 유효)
_MAX_WORKERS = 16


def _find_textures_dir(spp_path: Path) -> Path | None:
    """SPP에 명확히 대응하는 텍스처 폴더만 탐색합니다."""
    parent = spp_path.parent

    for suffix in _STEM_TEXTURE_DIR_SUFFIXES:
        d = parent / f"{spp_path.stem}{suffix}"
        if d.is_dir():
            return d

    return None


@dataclass(kw_only=True)
class SPPFileInfo(AssetFileInfo):
    PATH_FIELD = "spp_path"
    FILE_TYPE  = "SPP"

    spp_path:     Path
    textures_dir: Path | None    # 인접 텍스처 폴더
    texture_sets: list[str] = field(default_factory=list)


def _process_one(spp_path: Path) -> SPPFileInfo | None:
    """단일 SPP 파일의 메타데이터를 수집합니다 (스레드 풀에서 병렬 실행)."""
    try:
        migrate_legacy_sidecars(spp_path)
        preview = preview_path_for(spp_path)
        stat = spp_path.stat()
        try:
            texture_sets = get_texture_set_names(spp_path)
        except Exception:
            texture_sets = []
        return SPPFileInfo(
            spp_path       = spp_path,
            thumbnail_path = preview if preview.exists() else None,
            hash_path      = hash_path_for(spp_path),
            textures_dir   = _find_textures_dir(spp_path),
            file_size      = stat.st_size,
            modified_at    = datetime.fromtimestamp(stat.st_mtime),
            texture_sets   = texture_sets,
            rating         = get_rating(spp_path),
        )
    except OSError:
        return None


def scan_spp_files(
    root: Path,
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    progress_callback=None,
) -> list[SPPFileInfo]:
    """
    root 하위의 모든 .spp 파일을 재귀 탐색하여 SPPFileInfo 목록을 반환합니다.

    파일명에 'autosave'가 포함된 SPP 파일은 자동 제외됩니다.
    ZIP 파싱(텍스처 세트 이름 수집)은 ThreadPoolExecutor 로 병렬 처리합니다.

    Parameters
    ----------
    root : Path
        탐색 시작 폴더
    exclude_dirs : frozenset[str]
        무시할 폴더명 집합
    progress_callback : callable(count, filename) | None
        파일 발견 시마다 호출되는 콜백 (백그라운드 스레드에서 호출됨)

    Returns
    -------
    list[SPPFileInfo]
        spp_path 기준 알파벳 정렬
    """
    # 1단계: 경로만 수집 (stat 없이 빠르게)
    spp_paths = [
        p for p in iter_paths(root)
        if p.suffix.lower() == ".spp" and not _is_excluded(p, exclude_dirs)
        and "autosave" not in p.name.lower()
    ]

    if not spp_paths:
        return []

    results: list[SPPFileInfo] = []
    n_workers = min(_MAX_WORKERS, len(spp_paths))

    # 2단계: ZIP 파싱을 스레드 풀에서 병렬 실행
    with concurrent.futures.ThreadPoolExecutor(max_workers=n_workers) as pool:
        future_map = {pool.submit(_process_one, p): p for p in spp_paths}

        try:
            for future in concurrent.futures.as_completed(future_map):
                check_cancelled()
                try:
                    info = future.result()
                except Exception:
                    info = None
                if info is not None:
                    results.append(info)
                    if progress_callback:
                        progress_callback(len(results), info.spp_path.name)
        except OperationCancelled:
            pool.shutdown(wait=False, cancel_futures=True)   # 시작하지 않은 파일은 건너뜀
            raise

    # 알파벳 정렬 (as_completed 는 완료 순이므로 마지막에 정렬)
    results.sort(key=lambda i: i.spp_path)
    return results
