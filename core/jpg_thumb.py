"""
core/jpg_thumb.py — JPG 파일에서 썸네일 추출 (2단계 폴백 + Contain 스케일링)

추출 우선순위:
  1. EXIF 임베디드 썸네일 (APP1 IFD1 ThumbnailOffset/ThumbnailLength)
  2. Pillow 전체 디코딩 + EXIF Orientation 자동 보정
"""
from __future__ import annotations

from pathlib import Path

from .thumb_canvas import save_contain_thumb


def _extract_exif_thumb(jpg_path: Path):
    """
    EXIF IFD1 에 내장된 JPEG 썸네일을 추출합니다.
    성공 시 PIL.Image (RGB), 실패 시 None 반환.
    """
    try:
        from PIL import Image
        from io import BytesIO

        with Image.open(str(jpg_path)) as img:
            exif_data = img._getexif()  # type: ignore[attr-defined]
            if exif_data is None:
                return None

        # EXIF IFD1 썸네일: tag 513 (ThumbnailOffset) + 514 (ThumbnailLength)
        offset = exif_data.get(513)
        length = exif_data.get(514)
        if not offset or not length:
            return None

        with jpg_path.open("rb") as f:
            f.seek(offset)
            data = f.read(length)

        thumb = Image.open(BytesIO(data))
        thumb.load()
        return thumb.convert("RGB")
    except Exception:
        pass
    return None


def _open_full_jpg(jpg_path: Path):
    """
    Pillow 로 JPG 전체를 디코딩하고 EXIF Orientation 을 자동 보정합니다.
    실패 시 None 반환.
    """
    try:
        from PIL import Image, ImageOps
        img = Image.open(str(jpg_path))
        img.load()
        img = ImageOps.exif_transpose(img)  # 회전/반전 태그 적용
        return img.convert("RGB")
    except Exception:
        pass
    return None


def generate_thumbnail(jpg_path: Path, output_path: Path, size: int = 512) -> bool:
    """
    JPG 파일에서 썸네일을 생성하고 output_path 에 PNG로 저장합니다.

    2단계 추출 전략:
      1. EXIF IFD1 내장 썸네일
      2. Pillow 전체 디코딩 + EXIF Orientation 보정

    Returns
    -------
    bool
        성공 시 True, 실패 시 False
    """
    img = _extract_exif_thumb(jpg_path)
    if img is None:
        img = _open_full_jpg(jpg_path)
    if img is None:
        return False

    return save_contain_thumb(img, output_path, size)
