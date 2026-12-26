"""
core/asset_info.py — 단일 파일 에셋(BLEND / PSD / JPG / FBX / HIP / SPP) 공통 기반

새 파일 형식을 추가할 때는
  1. AssetFileInfo 를 상속해 경로 필드와 PATH_FIELD / FILE_TYPE 을 지정하고
  2. scan_assets() 로 스캔 함수를 만든 뒤
  3. ThumbnailWorker 하위 클래스를 만들고
  4. core/sidecar.py 의 ASSET_EXTENSIONS 에 확장자를 추가하고
  5. ui/asset_modes.py 에 모드를 등록합니다.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import ClassVar, TypeVar

from .rater import get_rating
from .cancellation import check_cancelled
from .scanner import DEFAULT_EXCLUDE_DIRS, _is_excluded, iter_paths
from .sidecar import hash_path_for, migrate_legacy_sidecars, preview_path_for


@dataclass(kw_only=True)
class AssetFileInfo:
    """SBSFileInfo 와 duck-typing 호환되는 파일 정보 (그리드 / 해시 / 태그 공용)."""
    PATH_FIELD: ClassVar[str]      # 하위 클래스의 원본 경로 필드 이름
    FILE_TYPE:  ClassVar[str]

    thumbnail_path: Path | None    # 썸네일 존재 시
    hash_path:      Path           # 해시 파일 경로 (존재 여부 무관)
    file_size:      int
    modified_at:    datetime
    hash_changed:   bool = False
    rating:         int  = 0

    @property
    def sbs_path(self) -> Path:
        """원본 파일 경로. 파일 형식과 무관하게 쓰는 공통 이름입니다."""
        return getattr(self, self.PATH_FIELD)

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
        return False

    @property
    def sbsar_path(self) -> Path | None:
        return None

    @property
    def file_type(self) -> str:
        return self.FILE_TYPE


InfoT = TypeVar("InfoT", bound=AssetFileInfo)


def scan_assets(
    root: Path,
    info_cls: type[InfoT],
    extensions: Iterable[str],
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS,
    progress_callback=None,
) -> list[InfoT]:
    """
    root 하위에서 extensions(소문자, 점 포함) 파일을 찾아 경로순으로 반환합니다.

    progress_callback(count, filename) 은 파일을 찾을 때마다 호출됩니다.
    읽을 수 없는 파일은 건너뜁니다.
    """
    wanted = frozenset(extensions)
    paths = sorted(
        p for p in iter_paths(root)
        if p.suffix.lower() in wanted and not _is_excluded(p, exclude_dirs) and p.is_file()
    )

    results: list[InfoT] = []
    for path in paths:
        check_cancelled()
        try:
            migrate_legacy_sidecars(path)
            stat    = path.stat()
            preview = preview_path_for(path)
            results.append(info_cls(
                **{info_cls.PATH_FIELD: path},
                thumbnail_path = preview if preview.exists() else None,
                hash_path      = hash_path_for(path),
                file_size      = stat.st_size,
                modified_at    = datetime.fromtimestamp(stat.st_mtime),
                rating         = get_rating(path),
            ))
        except OSError:
            continue
        if progress_callback:
            progress_callback(len(results), path.name)
    return results


def select_targets(infos: list, changed_only: bool) -> list:
    """썸네일을 만들 대상: 전체, 또는 변경됐거나 썸네일이 없는 파일."""
    return [
        i for i in infos
        if not changed_only or i.hash_changed or not i.has_thumbnail
    ]
