"""tests/test_image_validator.py"""
import numpy as np
import pytest
from PIL import Image

from core.image_validator import (
    ImageQuality, check_image, is_bad_image, validate_and_remove,
)


def test_normal_image_ok(normal_image):
    assert check_image(normal_image) == ImageQuality.OK


def test_black_image_detected(black_image):
    assert check_image(black_image) == ImageQuality.TOO_DARK


def test_white_image_detected(white_image):
    assert check_image(white_image) == ImageQuality.TOO_BRIGHT


def test_solid_mid_grey(tmp_path):
    """중간 밝기 단색 이미지 → SOLID."""
    arr = np.full((64, 64, 3), 128, dtype=np.uint8)
    path = tmp_path / "solid.png"
    Image.fromarray(arr).save(str(path))
    result = check_image(path)
    assert result == ImageQuality.SOLID


def test_is_bad_image(black_image, normal_image):
    assert is_bad_image(black_image) is True
    assert is_bad_image(normal_image) is False


def test_validate_removes_bad_image(black_image, tmp_path):
    hash_path = tmp_path / "test.sha256"
    hash_path.write_text("abc  test.sbs  2026-01-01T00:00:00\n")

    quality = validate_and_remove(black_image, hash_path)
    assert quality == ImageQuality.TOO_DARK
    assert not black_image.exists()
    assert not hash_path.exists()


def test_validate_keeps_good_image(normal_image):
    quality = validate_and_remove(normal_image)
    assert quality == ImageQuality.OK
    assert normal_image.exists()


def test_rgba_image(tmp_path):
    """RGBA 이미지도 올바르게 처리."""
    arr = np.random.randint(50, 200, (64, 64, 4), dtype=np.uint8)
    path = tmp_path / "rgba.png"
    Image.fromarray(arr, "RGBA").save(str(path))
    assert check_image(path) == ImageQuality.OK
