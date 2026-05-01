"""
core/jpg_thumb.py — JPG 파일에서 썸네일 추출 (2단계 폴백 + Contain 스케일링)

추출 우선순위:
  1. EXIF 임베디드 썸네일 (APP1 IFD1 ThumbnailOffset/ThumbnailLength)
  2. Pillow 전체 디코딩 + EXIF Orientation 자동 보정
"""
from __future__ import annotations

from pathlib import Path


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


def _make_contain_thumb(img, size: int):
    """
    Contain 스케일링: 가장 긴 변이 size px에 맞도록 축소 후
    다크 그레이(#282828) 정사각형 캔버스 중앙에 배치합니다.
    원본 비율이 유지되며 여백은 배경색으로 채워집니다.
    JPG 는 투명도가 없으므로 mask=None.
    """
    from PIL import Image

    w, h = img.size
    if max(w, h) == 0:
        return Image.new("RGB", (size, size), (40, 40, 40))

    scale = size / max(w, h)
    new_w = max(1, round(w * scale))
    new_h = max(1, round(h * scale))
    resized = img.resize((new_w, new_h), Image.LANCZOS)

    canvas = Image.new("RGB", (size, size), (40, 40, 40))
    x = (size - new_w) // 2
    y = (size - new_h) // 2
    canvas.paste(resized, (x, y))
    return canvas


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

    try:
        result = _make_contain_thumb(img, size)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        result.save(str(output_path), "PNG")
        return True
    except Exception:
        return False
