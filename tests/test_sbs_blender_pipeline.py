from __future__ import annotations

from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from core.batch_runner import _CFG, _SD, FileStatus, _run_pipeline
from core.scanner import SBSFileInfo


def _make_sd(tmp_path: Path) -> _SD:
    install = tmp_path / "SD"
    install.mkdir()
    return _SD({
        "sbsrender": str(install / "sbsrender.exe"),
        "sbscooker": str(install / "sbscooker.exe"),
        "sbsupdater": str(install / "sbsupdater.exe"),
        "sd_packages": str(install / "resources" / "packages"),
        "sd_app": str(install / "Adobe Substance 3D Designer.exe"),
    })


def _make_cfg(**overrides) -> _CFG:
    defaults = {
        "blender_path": "",
        "exposure": 0.0,
        "render_timeout": 10,
        "sbsar_output_mode": "same_as_sbs",
        "sbsar_custom_output": "",
        "sampler_install_path": "ignored-for-sbs-thumbnails",
        "tessellation": 4,
        "thumbnail_resolution": 1024,
    }
    defaults.update(overrides)
    return _CFG(defaults)


def _make_info(tmp_path: Path) -> SBSFileInfo:
    sbs = tmp_path / "Mat.sbs"
    sbs.write_bytes(b"fake")
    return SBSFileInfo(
        sbs_path=sbs,
        sbsar_path=None,
        thumbnail_path=None,
        hash_path=tmp_path / "thumbnail" / "Mat.sha256",
        file_size=sbs.stat().st_size,
        modified_at=datetime.now(),
        hash_changed=True,
    )


def test_3d_pipeline_uses_sbsar_textures_and_blender_512(tmp_path):
    info = _make_info(tmp_path)
    sd = _make_sd(tmp_path)
    cfg = _make_cfg()
    sbsar = tmp_path / "Mat.sbsar"
    blender = tmp_path / "blender.exe"
    blender.touch()

    calls: dict[str, object] = {}

    def fake_render_thumbnail(**kwargs):
        calls.update(kwargs)
        output = kwargs["output_path"]
        output.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (512, 512), (120, 80, 60)).save(output)
        return output

    with patch("core.batch_runner.upgrade_sbs"), \
         patch("core.batch_runner.cook_to_sbsar", return_value=sbsar), \
         patch("core.batch_runner._export_preview") as mock_export, \
         patch("core.batch_runner.find_blender", return_value=blender), \
         patch("core.batch_runner.render_thumbnail", side_effect=fake_render_thumbnail), \
         patch("core.batch_runner.save_hash") as mock_hash:
        result = _run_pipeline(info, sd, cfg, thumbnail_mode="3d")

    assert result.status == FileStatus.SUCCESS
    assert result.thumbnail_path == tmp_path / "thumbnail" / "Mat.sbs_preview.png"
    mock_export.assert_called_once_with(
        info.sbs_path,
        sbsar,
        tmp_path / "Textures",
        sd,
        cfg,
        resolution=512,
    )
    assert calls["sbsar_path"] == sbsar
    assert calls["textures_dir"] == tmp_path / "Textures"
    assert calls["blender"] == blender
    assert calls["resolution"] == 512
    mock_hash.assert_called_once_with(info)


def test_3d_pipeline_fails_when_blender_is_missing(tmp_path):
    info = _make_info(tmp_path)
    sd = _make_sd(tmp_path)
    cfg = _make_cfg()
    sbsar = tmp_path / "Mat.sbsar"

    with patch("core.batch_runner.upgrade_sbs"), \
         patch("core.batch_runner.cook_to_sbsar", return_value=sbsar), \
         patch("core.batch_runner._export_preview"), \
         patch("core.batch_runner.find_blender", return_value=None), \
         patch("core.batch_runner.render_thumbnail") as mock_render:
        result = _run_pipeline(info, sd, cfg, thumbnail_mode="3d")

    assert result.status == FileStatus.FAILED_RENDER
    assert "Blender" in result.error_msg
    mock_render.assert_not_called()


def test_3d_pipeline_skips_render_when_textures_never_complete(tmp_path):
    info = _make_info(tmp_path)
    sd = _make_sd(tmp_path)
    cfg = _make_cfg()
    sbsar = tmp_path / "Mat.sbsar"
    blender = tmp_path / "blender.exe"
    blender.touch()

    with patch("core.batch_runner.upgrade_sbs"), \
         patch("core.batch_runner.cook_to_sbsar", return_value=sbsar), \
         patch("core.batch_runner._export_preview", return_value=False), \
         patch("core.batch_runner._missing_preview_texture_channels", return_value=["basecolor", "normal"]), \
         patch("core.batch_runner.find_blender", return_value=blender), \
         patch("core.batch_runner.render_thumbnail") as mock_render:
        result = _run_pipeline(info, sd, cfg, thumbnail_mode="3d")

    assert result.status == FileStatus.FAILED_RENDER
    assert "스킵" in result.error_msg
    assert "basecolor, normal" in result.error_msg
    mock_render.assert_not_called()


def test_2d_pipeline_does_not_require_blender_or_texture_export(tmp_path):
    info = _make_info(tmp_path)
    sd = _make_sd(tmp_path)
    cfg = _make_cfg()
    sbsar = tmp_path / "Mat.sbsar"

    with patch("core.batch_runner.upgrade_sbs"), \
         patch("core.batch_runner.cook_to_sbsar", return_value=sbsar), \
         patch("core.batch_runner.export_basecolor_thumbnail") as mock_2d, \
         patch("core.batch_runner._export_preview") as mock_export, \
         patch("core.batch_runner.find_blender") as mock_find_blender, \
         patch("core.batch_runner.save_hash"):
        result = _run_pipeline(info, sd, cfg, thumbnail_mode="2d")

    assert result.status == FileStatus.SUCCESS
    mock_2d.assert_called_once()
    mock_export.assert_not_called()
    mock_find_blender.assert_not_called()
