"""
tests/test_render_from_textures.py — Textures 폴더 → 썸네일 생성 테스트
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from core.renderer import (
    RendererError,
    find_basecolor_in_folder,
    make_thumbnail_from_texture,
    thumbnail_path_for,
)


# ── 헬퍼 ──────────────────────────────────────────────────────────────────────

def _make_png(path: Path, size: int = 64) -> None:
    arr = np.random.randint(50, 200, (size, size, 3), dtype=np.uint8)
    Image.fromarray(arr).save(str(path))


# ── find_basecolor_in_folder ───────────────────────────────────────────────────

def test_find_basecolor_picks_basecolor_keyword(tmp_path):
    tex = tmp_path / "Textures"
    tex.mkdir()
    _make_png(tex / "Mat_Roughness.png")
    _make_png(tex / "Mat_BaseColor.png")
    _make_png(tex / "Mat_Normal.png")
    result = find_basecolor_in_folder(tex)
    assert result is not None
    assert "basecolor" in result.name.lower()


def test_find_basecolor_picks_diffuse_when_no_basecolor(tmp_path):
    tex = tmp_path / "Textures"
    tex.mkdir()
    _make_png(tex / "Mat_Normal.png")
    _make_png(tex / "Mat_Diffuse.png")
    result = find_basecolor_in_folder(tex)
    assert result is not None
    assert "diffuse" in result.name.lower()


def test_find_basecolor_fallback_to_first_file(tmp_path):
    tex = tmp_path / "Textures"
    tex.mkdir()
    _make_png(tex / "Mat_Normal.png")
    _make_png(tex / "Mat_Roughness.png")
    result = find_basecolor_in_folder(tex)
    assert result is not None  # 첫 번째 파일 반환


def test_find_basecolor_returns_none_for_empty_folder(tmp_path):
    tex = tmp_path / "Textures"
    tex.mkdir()
    assert find_basecolor_in_folder(tex) is None


def test_find_basecolor_returns_none_for_nonexistent_folder(tmp_path):
    assert find_basecolor_in_folder(tmp_path / "NoSuchFolder") is None


def test_find_basecolor_finds_jpg_extension(tmp_path):
    tex = tmp_path / "Textures"
    tex.mkdir()
    img = Image.new("RGB", (64, 64), color=(100, 100, 100))
    img.save(str(tex / "Mat_BaseColor.jpg"), "JPEG")
    result = find_basecolor_in_folder(tex)
    assert result is not None
    assert result.suffix.lower() == ".jpg"


def test_find_basecolor_priority_order(tmp_path):
    """albedo < diffuse < basecolor 우선순위 확인."""
    tex = tmp_path / "Textures"
    tex.mkdir()
    _make_png(tex / "Mat_Albedo.png")
    _make_png(tex / "Mat_Diffuse.png")
    _make_png(tex / "Mat_BaseColor.png")
    result = find_basecolor_in_folder(tex)
    assert result is not None
    assert "basecolor" in result.name.lower()


# ── make_thumbnail_from_texture ────────────────────────────────────────────────

def test_make_thumbnail_resizes_to_resolution(tmp_path):
    src = tmp_path / "BaseColor.png"
    _make_png(src, 512)
    out = tmp_path / "thumb.png"
    make_thumbnail_from_texture(src, out, resolution=128)
    with Image.open(out) as img:
        assert img.size == (128, 128)


def test_make_thumbnail_creates_parent_dir(tmp_path):
    src = tmp_path / "BaseColor.png"
    _make_png(src, 64)
    out = tmp_path / "sub" / "dir" / "thumb.png"
    make_thumbnail_from_texture(src, out, resolution=64)
    assert out.exists()


def test_make_thumbnail_returns_output_path(tmp_path):
    src = tmp_path / "BaseColor.png"
    _make_png(src, 64)
    out = tmp_path / "thumb.png"
    result = make_thumbnail_from_texture(src, out, resolution=64)
    assert result == out


def test_make_thumbnail_converts_to_rgb(tmp_path):
    """RGBA 이미지를 RGB로 변환해 저장해야 함."""
    src = tmp_path / "BaseColor.png"
    arr = np.zeros((64, 64, 4), dtype=np.uint8)
    arr[:, :, 3] = 255
    Image.fromarray(arr, mode="RGBA").save(str(src))
    out = tmp_path / "thumb.png"
    make_thumbnail_from_texture(src, out, resolution=64)
    with Image.open(out) as img:
        assert img.mode == "RGB"


def test_make_thumbnail_raises_on_invalid_src(tmp_path):
    src = tmp_path / "corrupt.png"
    src.write_bytes(b"\x89PNG\r\n\x1a\n")  # PNG 헤더만 있는 손상 파일
    out = tmp_path / "thumb.png"
    with pytest.raises(RendererError):
        make_thumbnail_from_texture(src, out, resolution=64)


# ── 통합 시나리오: Render 버튼 로직 ──────────────────────────────────────────

def test_render_flow_no_textures_dir_skips(tmp_path):
    """Textures/ 폴더가 없으면 find_basecolor_in_folder가 None을 반환해야 함."""
    sbs_parent = tmp_path / "MyMat"
    sbs_parent.mkdir()
    textures_dir = sbs_parent / "Textures"  # 폴더 없음
    assert find_basecolor_in_folder(textures_dir) is None


def test_render_flow_full_pipeline(tmp_path):
    """Textures 폴더 → find → make_thumbnail 전체 파이프라인 성공 확인."""
    sbs_parent = tmp_path / "MyMat"
    sbs_parent.mkdir()
    tex_dir = sbs_parent / "Textures"
    tex_dir.mkdir()
    _make_png(tex_dir / "MyMat_BaseColor.png", 256)

    sbs_path = sbs_parent / "MyMat.sbs"
    sbs_path.touch()

    best = find_basecolor_in_folder(tex_dir)
    assert best is not None

    thumb = thumbnail_path_for(sbs_path)
    result = make_thumbnail_from_texture(best, thumb, resolution=128)
    assert result.exists()
    with Image.open(result) as img:
        assert img.size == (128, 128)


def test_render_flow_multiple_items(tmp_path):
    """여러 SBS 항목에 대해 각각 Textures/ 폴더를 처리해야 함."""
    ok_count = 0
    skip_count = 0

    for name in ["MatA", "MatB", "MatC"]:
        d = tmp_path / name
        d.mkdir()
        sbs = d / f"{name}.sbs"
        sbs.touch()
        tex_dir = d / "Textures"

        if name != "MatB":  # MatB는 Textures 폴더 없음
            tex_dir.mkdir()
            _make_png(tex_dir / f"{name}_BaseColor.png", 64)

        best = find_basecolor_in_folder(tex_dir)
        if best is None:
            skip_count += 1
        else:
            thumb = thumbnail_path_for(sbs)
            make_thumbnail_from_texture(best, thumb, resolution=64)
            ok_count += 1

    assert ok_count == 2
    assert skip_count == 1
