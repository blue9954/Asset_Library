"""
tests/test_batch_export.py — batch_runner._export_preview 단위 테스트

우클릭 "모든 텍스쳐 내보내기" 방식(export_all_textures + SBSAR)이
배치 파이프라인에 올바르게 적용되는지 검증합니다.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, call, patch

import pytest
from PIL import Image

from core.batch_runner import _export_preview, _SD, _CFG


# ──────────────────────────────────────────────────
# 픽스처
# ──────────────────────────────────────────────────
def _make_sd(tmp_path: Path) -> _SD:
    """테스트용 _SD 헬퍼 객체 생성."""
    install = tmp_path / "SD"
    install.mkdir()
    py_dir = install / "Python"
    py_dir.mkdir()
    sd_app = install / "Adobe Substance 3D Designer.exe"
    sd_app.touch()
    (py_dir / "python.exe").touch()

    return _SD({
        "sbsrender":   str(install / "sbsrender.exe"),
        "sbscooker":   str(install / "sbscooker.exe"),
        "sbsupdater":  str(install / "sbsupdater.exe"),
        "sd_packages": str(install / "resources" / "packages"),
        "sd_app":      str(sd_app),
    })


def _make_cfg(**overrides) -> _CFG:
    defaults = {
        "thumbnail_resolution": 512,
        "render_timeout": 120,
        "sampler_install_path": "",
    }
    defaults.update(overrides)
    return _CFG(defaults)


def _make_real_png(path: Path, size: int = 16) -> Path:
    import numpy as np
    arr = np.random.randint(50, 200, (size, size, 3), dtype=np.uint8)
    Image.fromarray(arr).save(str(path))
    return path


# ──────────────────────────────────────────────────
# SD Python SDK 성공 시 export_all_textures 호출 안 함
# ──────────────────────────────────────────────────
def test_export_preview_sd_sdk_success_skips_sbsrender(tmp_path):
    sd = _make_sd(tmp_path)
    cfg = _make_cfg()
    sbs_path = tmp_path / "Mat.sbs"
    sbs_path.touch()
    sbsar_path = tmp_path / "Mat.sbsar"
    sbsar_path.touch()
    textures_dir = tmp_path / "Textures"

    exported_png = textures_dir / "Mat_BaseColor.png"

    def fake_export_via_sd(**kwargs):
        kwargs["output_dir"].mkdir(exist_ok=True)
        _make_real_png(exported_png)
        return [exported_png]

    with patch("core.batch_runner.export_via_sd", side_effect=fake_export_via_sd) as mock_sdk, \
         patch("core.batch_runner.export_all_textures") as mock_all:
        _export_preview(sbs_path, sbsar_path, textures_dir, sd, cfg)

    mock_sdk.assert_called_once()
    mock_all.assert_not_called()


# ──────────────────────────────────────────────────
# SD Python SDK 실패 → export_all_textures(SBSAR) 호출
# ──────────────────────────────────────────────────
def test_export_preview_falls_back_to_export_all_textures(tmp_path):
    sd = _make_sd(tmp_path)
    cfg = _make_cfg()
    sbs_path = tmp_path / "Mat.sbs"
    sbs_path.touch()
    sbsar_path = tmp_path / "Mat.sbsar"
    sbsar_path.touch()
    textures_dir = tmp_path / "Textures"

    with patch("core.batch_runner.export_via_sd", return_value=[]) as mock_sdk, \
         patch("core.batch_runner.export_all_textures") as mock_all:
        mock_all.return_value = [textures_dir / "Mat_basecolor.png"]
        _export_preview(sbs_path, sbsar_path, textures_dir, sd, cfg)

    mock_sdk.assert_called_once()
    mock_all.assert_called_once()


# ──────────────────────────────────────────────────
# fallback은 SBSAR 경로를 사용해야 함 (SBS 아님)
# ──────────────────────────────────────────────────
def test_export_preview_fallback_uses_sbsar_not_sbs(tmp_path):
    sd = _make_sd(tmp_path)
    cfg = _make_cfg()
    sbs_path = tmp_path / "Mat.sbs"
    sbs_path.touch()
    sbsar_path = tmp_path / "Mat.sbsar"
    sbsar_path.touch()
    textures_dir = tmp_path / "Textures"

    captured = {}

    def fake_export_all(**kwargs):
        captured["sbsar_path"] = kwargs["sbsar_path"]
        captured["output_dir"] = kwargs["output_dir"]
        return []

    with patch("core.batch_runner.export_via_sd", return_value=[]), \
         patch("core.batch_runner.export_all_textures", side_effect=fake_export_all):
        _export_preview(sbs_path, sbsar_path, textures_dir, sd, cfg)

    assert captured["sbsar_path"] == sbsar_path, "fallback은 SBS가 아닌 SBSAR를 사용해야 함"
    assert captured["output_dir"] == textures_dir


# ──────────────────────────────────────────────────
# fallback은 textures_dir (Textures/ 폴더)에 저장
# ──────────────────────────────────────────────────
def test_export_preview_output_goes_to_textures_dir(tmp_path):
    sd = _make_sd(tmp_path)
    cfg = _make_cfg()
    sbs_path = tmp_path / "Mat.sbs"
    sbs_path.touch()
    sbsar_path = tmp_path / "Mat.sbsar"
    sbsar_path.touch()
    textures_dir = tmp_path / "Textures"

    captured_dir = None

    def fake_export_all(**kwargs):
        nonlocal captured_dir
        captured_dir = kwargs["output_dir"]
        return []

    with patch("core.batch_runner.export_via_sd", return_value=[]), \
         patch("core.batch_runner.export_all_textures", side_effect=fake_export_all):
        _export_preview(sbs_path, sbsar_path, textures_dir, sd, cfg)

    assert captured_dir == textures_dir


# ──────────────────────────────────────────────────
# 양쪽 모두 실패해도 예외 미전파 (파이프라인 계속)
# ──────────────────────────────────────────────────
def test_export_preview_no_exception_on_total_failure(tmp_path):
    sd = _make_sd(tmp_path)
    cfg = _make_cfg()
    sbs_path = tmp_path / "Mat.sbs"
    sbs_path.touch()
    sbsar_path = tmp_path / "Mat.sbsar"
    sbsar_path.touch()
    textures_dir = tmp_path / "Textures"

    from core.renderer import RendererError

    with patch("core.batch_runner.export_via_sd", return_value=[]), \
         patch("core.batch_runner.export_all_textures", side_effect=RendererError("렌더 실패")):
        # 예외가 전파되지 않아야 함
        _export_preview(sbs_path, sbsar_path, textures_dir, sd, cfg)


# ──────────────────────────────────────────────────
# SD app 없으면 SDK 건너뛰고 바로 sbsrender 폴백
# ──────────────────────────────────────────────────
def test_export_preview_no_sd_app_skips_sdk(tmp_path):
    sd = _make_sd(tmp_path)
    # sd_app을 존재하지 않는 경로로 덮어씀
    sd.sd_app = tmp_path / "nonexistent.exe"
    cfg = _make_cfg()
    sbs_path = tmp_path / "Mat.sbs"
    sbs_path.touch()
    sbsar_path = tmp_path / "Mat.sbsar"
    sbsar_path.touch()
    textures_dir = tmp_path / "Textures"

    with patch("core.batch_runner.export_via_sd") as mock_sdk, \
         patch("core.batch_runner.export_all_textures", return_value=[]) as mock_all:
        _export_preview(sbs_path, sbsar_path, textures_dir, sd, cfg)

    mock_sdk.assert_not_called()
    mock_all.assert_called_once()


# ──────────────────────────────────────────────────
# resolution/timeout이 cfg에서 올바르게 전달되는지 확인
# ──────────────────────────────────────────────────
def test_export_preview_passes_resolution_and_timeout(tmp_path):
    sd = _make_sd(tmp_path)
    cfg = _make_cfg(thumbnail_resolution=256, render_timeout=60)
    sbs_path = tmp_path / "Mat.sbs"
    sbs_path.touch()
    sbsar_path = tmp_path / "Mat.sbsar"
    sbsar_path.touch()
    textures_dir = tmp_path / "Textures"

    captured = {}

    def fake_export_all(**kwargs):
        captured.update(kwargs)
        return []

    with patch("core.batch_runner.export_via_sd", return_value=[]), \
         patch("core.batch_runner.export_all_textures", side_effect=fake_export_all):
        _export_preview(sbs_path, sbsar_path, textures_dir, sd, cfg)

    assert captured["resolution"] == 256
    assert captured["timeout"] == 60
