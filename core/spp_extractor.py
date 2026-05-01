"""
core/spp_extractor.py — SPP ZIP 아카이브 파서

.spp 파일은 ZIP 아카이브입니다. 내부 구조:
  Painter 8.x+ : thumbnail.png (루트)
  이전 버전     : thumbnail/thumbnail.png 또는 없음
  공통           : linked-resources/, bookmarks/ (뷰포트 스크린샷)
"""
from __future__ import annotations

import zipfile
from pathlib import Path

# 버전별 내장 썸네일 후보 경로 (우선순위 순)
_THUMBNAIL_CANDIDATES = (
    "thumbnail.png",
    "thumbnail/thumbnail.png",
    "Thumbnail/thumbnail.png",
    "preview.png",
    "Preview/preview.png",
)

_IMAGE_EXTS = frozenset({".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".bmp", ".exr"})

# ZIP 내 텍스처를 담는 최상위 폴더 이름 후보
_TEXTURE_DIRS = frozenset({"linked-resources", "textures", "resources", "maps"})


def extract_embedded_thumbnail(spp_path: Path, output_path: Path) -> bool:
    """
    SPP ZIP에서 내장 썸네일을 추출합니다.

    탐색 순서:
      1. 알려진 후보 경로 (thumbnail.png 등)
      2. 이름에 thumbnail/preview/thumb 포함된 이미지 (가장 큰 파일 우선)
      3. ZIP 루트 레벨의 PNG/JPEG (1 KB 이상, 가장 큰 파일 우선)

    Returns
    -------
    bool
        True = 추출 성공, False = 내장 썸네일 없음 또는 오류
    """
    _KEYWORDS = ("thumbnail", "preview", "thumb")

    def _write(zf: zipfile.ZipFile, name: str) -> bool:
        try:
            data = zf.read(name)
            if len(data) > 100:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_bytes(data)
                return output_path.stat().st_size > 0
        except (KeyError, OSError):
            pass
        return False

    try:
        with zipfile.ZipFile(spp_path, "r") as zf:
            name_set = set(zf.namelist())
            infos    = zf.infolist()

            # 1단계: 알려진 후보 경로
            for candidate in _THUMBNAIL_CANDIDATES:
                if candidate in name_set and _write(zf, candidate):
                    return True

            # 2단계: 이름에 키워드 포함된 이미지 (크기 내림차순)
            for info in sorted(infos, key=lambda i: i.file_size, reverse=True):
                lower  = info.filename.lower()
                suffix = Path(info.filename).suffix.lower()
                if (any(k in lower for k in _KEYWORDS)
                        and suffix in _IMAGE_EXTS
                        and info.file_size > 100):
                    if _write(zf, info.filename):
                        return True

            # 3단계: ZIP 루트의 PNG/JPEG 1KB 이상 (크기 내림차순)
            root_images = sorted(
                (i for i in infos
                 if "/" not in i.filename
                 and Path(i.filename).suffix.lower() in (".png", ".jpg", ".jpeg")
                 and i.file_size > 1000),
                key=lambda i: i.file_size,
                reverse=True,
            )
            for info in root_images:
                if _write(zf, info.filename):
                    return True

    except (zipfile.BadZipFile, OSError):
        pass
    return False


def extract_textures_from_spp(spp_path: Path, output_dir: Path) -> list[Path]:
    """
    SPP ZIP의 linked-resources / textures 폴더에서 이미지 파일을 추출합니다.

    Returns
    -------
    list[Path]
        추출된 파일 경로 목록 (0개일 수 있음)
    """
    extracted: list[Path] = []
    try:
        with zipfile.ZipFile(spp_path, "r") as zf:
            output_dir.mkdir(parents=True, exist_ok=True)
            for name in zf.namelist():
                parts = Path(name).parts
                if len(parts) < 2:
                    continue
                if parts[0].lower() not in _TEXTURE_DIRS:
                    continue
                if Path(parts[-1]).suffix.lower() not in _IMAGE_EXTS:
                    continue
                try:
                    data = zf.read(name)
                    if not data:
                        continue
                    dest = output_dir / Path(parts[-1])
                    # 동일 파일명 충돌 방지
                    if dest.exists():
                        dest = output_dir / f"{Path(parts[-2])}_{Path(parts[-1])}"
                    dest.write_bytes(data)
                    extracted.append(dest)
                except (KeyError, OSError):
                    continue
    except (zipfile.BadZipFile, OSError):
        pass
    return extracted


def get_texture_set_names(spp_path: Path) -> list[str]:
    """
    SPP 내 텍스처 세트 이름 목록을 반환합니다.
    포맷이 버전마다 달라 실패 시 빈 리스트를 반환합니다.
    """
    try:
        with zipfile.ZipFile(spp_path, "r") as zf:
            names = zf.namelist()

        texture_sets: set[str] = set()
        for name in names:
            parts = Path(name).parts
            if len(parts) >= 2 and parts[0].lower() in (
                "texturesets", "texture_sets", "texture-sets"
            ):
                texture_sets.add(parts[1])

        if texture_sets:
            return sorted(texture_sets)

        # 폴백: 루트 폴더 중 "texture" 또는 "set" 포함
        root_dirs = {Path(n).parts[0] for n in names if len(Path(n).parts) > 1}
        return sorted(
            d for d in root_dirs
            if "texture" in d.lower() or "set" in d.lower()
        )
    except (zipfile.BadZipFile, OSError):
        return []


def is_valid_spp(spp_path: Path) -> bool:
    """파일이 유효한 SPP(ZIP) 아카이브인지 확인합니다."""
    try:
        with zipfile.ZipFile(spp_path, "r") as zf:
            return len(zf.namelist()) > 0
    except (zipfile.BadZipFile, OSError):
        return False
