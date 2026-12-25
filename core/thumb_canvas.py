"""
core/thumb_canvas.py — 원본 비율을 유지한 정사각형 썸네일 저장 (JPG / PSD 공용)
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

_BACKGROUND = (40, 40, 40)   # #282828


def make_contain_thumb(img: Image.Image, size: int) -> Image.Image:
    """긴 변을 size 에 맞춰 축소·확대한 뒤 다크 그레이 캔버스 중앙에 배치합니다."""
    canvas = Image.new("RGB", (size, size), _BACKGROUND)
    w, h = img.size
    if max(w, h) == 0:
        return canvas

    scale   = size / max(w, h)
    resized = img.resize(
        (max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS,
    )
    offset = ((size - resized.width) // 2, (size - resized.height) // 2)
    canvas.paste(resized, offset, resized if resized.mode == "RGBA" else None)
    return canvas


def save_contain_thumb(img: Image.Image, output_path: Path, size: int) -> bool:
    try:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        make_contain_thumb(img, size).save(str(output_path), "PNG")
        return True
    except Exception:
        return False
