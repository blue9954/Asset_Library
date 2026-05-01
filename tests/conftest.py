"""
tests/conftest.py — 공통 픽스처
"""
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from core.scanner import SBSFileInfo


@pytest.fixture
def tmp_workspace(tmp_path):
    """임시 작업 폴더 + 가짜 SBS 파일 구조."""
    # 027_Forest_Floor/Forest_Floor.sbs
    f1 = tmp_path / "027_Forest_Floor" / "Forest_Floor.sbs"
    f1.parent.mkdir()
    f1.write_text("<graph>forest</graph>", encoding="utf-8")

    # 028_Rock/Rock.sbs
    f2 = tmp_path / "028_Rock" / "Rock.sbs"
    f2.parent.mkdir()
    f2.write_text("<graph>rock</graph>", encoding="utf-8")

    return tmp_path


@pytest.fixture
def sbs_info(tmp_workspace):
    """단일 SBSFileInfo 픽스처."""
    sbs = tmp_workspace / "027_Forest_Floor" / "Forest_Floor.sbs"
    return SBSFileInfo(
        sbs_path       = sbs,
        sbsar_path     = None,
        thumbnail_path = None,
        hash_path      = sbs.parent / "Forest_Floor.sha256",
        file_size      = sbs.stat().st_size,
        modified_at    = datetime.fromtimestamp(sbs.stat().st_mtime),
    )


def make_image(path: Path, r: int, g: int, b: int, size: int = 64) -> Path:
    """단색 PNG 이미지 생성 헬퍼."""
    arr = np.full((size, size, 3), [r, g, b], dtype=np.uint8)
    Image.fromarray(arr).save(str(path))
    return path


@pytest.fixture
def black_image(tmp_path):
    return make_image(tmp_path / "black.png", 0, 0, 0)


@pytest.fixture
def white_image(tmp_path):
    return make_image(tmp_path / "white.png", 255, 255, 255)


@pytest.fixture
def normal_image(tmp_path):
    """정상 노이즈 이미지."""
    arr = np.random.randint(50, 200, (64, 64, 3), dtype=np.uint8)
    path = tmp_path / "normal.png"
    Image.fromarray(arr).save(str(path))
    return path
