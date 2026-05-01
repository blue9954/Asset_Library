"""
core/image_validator.py — 불량 이미지 감지 및 제거

제거 기준:
  - 완전히 검은 이미지: 평균 밝기 < 5/255
  - 완전히 흰 이미지: 평균 밝기 > 250/255
  - 단색 이미지:       픽셀 표준편차 < 2.0
"""
from __future__ import annotations

from enum import Enum, auto
from pathlib import Path

import numpy as np
from PIL import Image


class ImageQuality(Enum):
    OK       = auto()
    TOO_DARK = auto()   # 완전히 검음
    TOO_BRIGHT = auto() # 완전히 흼
    SOLID    = auto()   # 단색 (표준편차 부족)


# 판정 임계값
_DARK_THRESHOLD   = 5.0    # 평균 밝기 < 이 값 → TOO_DARK
_BRIGHT_THRESHOLD = 250.0  # 평균 밝기 > 이 값 → TOO_BRIGHT
_STD_THRESHOLD    = 2.0    # 표준편차 < 이 값 → SOLID


def check_image(image_path: Path) -> ImageQuality:
    """
    이미지 파일의 품질을 판정합니다.

    Parameters
    ----------
    image_path : Path
        검사할 PNG/JPG 경로

    Returns
    -------
    ImageQuality
        품질 판정 결과
    """
    with Image.open(image_path) as img:
        # RGBA → RGB (알파 채널 제거)
        if img.mode in ("RGBA", "LA"):
            bg = Image.new("RGB", img.size, (128, 128, 128))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")

        arr = np.array(img, dtype=np.float32)  # shape: (H, W, 3)

    # 밝기: 평균 luminance (ITU-R BT.601)
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    mean_lum = float(lum.mean())
    std_lum  = float(lum.std())

    if mean_lum < _DARK_THRESHOLD:
        return ImageQuality.TOO_DARK
    if mean_lum > _BRIGHT_THRESHOLD:
        return ImageQuality.TOO_BRIGHT
    if std_lum < _STD_THRESHOLD:
        return ImageQuality.SOLID

    return ImageQuality.OK


def is_bad_image(image_path: Path) -> bool:
    """불량 이미지이면 True."""
    return check_image(image_path) != ImageQuality.OK


def validate_and_remove(
    image_path: Path,
    hash_path: Path | None = None,
) -> ImageQuality:
    """
    이미지를 검사하고 불량이면 파일을 삭제합니다.
    hash_path 가 제공되면 해시 파일도 함께 삭제합니다 (다음 실행 시 재렌더링 유도).

    Returns
    -------
    ImageQuality
        판정 결과 (OK 이면 파일 유지)
    """
    quality = check_image(image_path)
    if quality != ImageQuality.OK:
        image_path.unlink(missing_ok=True)
        if hash_path and hash_path.exists():
            hash_path.unlink()
    return quality
