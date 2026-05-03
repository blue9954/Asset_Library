from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from core.batch_runner import _CFG, _SD, _export_preview, _wait_for_preview_textures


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
        "thumbnail_resolution": 1024,
        "render_timeout": 120,
        "sampler_install_path": "ignored-for-sbs-thumbnails",
    }
    defaults.update(overrides)
    return _CFG(defaults)


def test_export_preview_uses_cooked_sbsar_for_512_preview_textures(tmp_path):
    sd = _make_sd(tmp_path)
    cfg = _make_cfg(render_timeout=60)
    sbs_path = tmp_path / "Mat.sbs"
    sbsar_path = tmp_path / "Mat.sbsar"
    textures_dir = tmp_path / "Textures"
    sbs_path.touch()
    sbsar_path.touch()

    with patch("core.batch_runner.export_preview_textures", return_value=[textures_dir / "Mat_BaseColor.png"]) as mock_preview, \
         patch("core.batch_runner._wait_for_preview_textures", return_value=(True, [], 0)) as mock_wait, \
         patch("core.batch_runner.export_all_textures") as mock_all:
        result = _export_preview(sbs_path, sbsar_path, textures_dir, sd, cfg, resolution=512)

    assert result is True
    mock_preview.assert_called_once_with(sd.sbsrender, sbsar_path, sbs_path, timeout=300)
    mock_wait.assert_called_once_with(textures_dir)
    mock_all.assert_not_called()


def test_export_preview_falls_back_to_sbsar_full_export_at_512(tmp_path):
    sd = _make_sd(tmp_path)
    cfg = _make_cfg(render_timeout=45)
    sbs_path = tmp_path / "Mat.sbs"
    sbsar_path = tmp_path / "Mat.sbsar"
    textures_dir = tmp_path / "Textures"
    sbs_path.touch()
    sbsar_path.touch()

    with patch("core.batch_runner.export_preview_textures", return_value=[]), \
         patch("core.batch_runner._wait_for_preview_textures", return_value=(False, ["basecolor"], 300)), \
         patch("core.batch_runner.export_all_textures", return_value=[]) as mock_all:
        result = _export_preview(sbs_path, sbsar_path, textures_dir, sd, cfg, resolution=512)

    assert result is False
    mock_all.assert_called_once_with(
        sbsrender=sd.sbsrender,
        sbsar_path=sbsar_path,
        output_dir=textures_dir,
        resolution=512,
        timeout=300,
    )


def test_export_preview_defaults_to_512_even_when_config_resolution_differs(tmp_path):
    sd = _make_sd(tmp_path)
    cfg = _make_cfg(thumbnail_resolution=2048)
    sbs_path = tmp_path / "Mat.sbs"
    sbsar_path = tmp_path / "Mat.sbsar"
    textures_dir = tmp_path / "Textures"
    sbs_path.touch()
    sbsar_path.touch()

    with patch("core.batch_runner.export_preview_textures", return_value=[]), \
         patch("core.batch_runner._wait_for_preview_textures", return_value=(False, ["normal"], 300)), \
         patch("core.batch_runner.export_all_textures", return_value=[]) as mock_all:
        _export_preview(sbs_path, sbsar_path, textures_dir, sd, cfg)

    assert mock_all.call_args.kwargs["resolution"] == 512


def test_export_preview_swallows_export_failures(tmp_path):
    from core.renderer import RendererError

    sd = _make_sd(tmp_path)
    cfg = _make_cfg()
    sbs_path = tmp_path / "Mat.sbs"
    sbsar_path = tmp_path / "Mat.sbsar"
    textures_dir = tmp_path / "Textures"
    sbs_path.touch()
    sbsar_path.touch()

    with patch("core.batch_runner.export_preview_textures", side_effect=RendererError("preview failed")), \
         patch("core.batch_runner.export_all_textures", side_effect=RendererError("full failed")), \
         patch("core.batch_runner._wait_for_preview_textures", return_value=(False, ["metallic"], 300)):
        assert _export_preview(sbs_path, sbsar_path, textures_dir, sd, cfg) is False


def test_wait_for_preview_textures_polls_until_all_channels_exist(tmp_path):
    states = [
        ["basecolor"],
        ["basecolor"],
        [],
    ]
    sleeps: list[float] = []

    def fake_missing(_textures_dir):
        return states.pop(0)

    with patch("core.batch_runner._missing_preview_texture_channels", side_effect=fake_missing):
        ready, missing, waited = _wait_for_preview_textures(
            tmp_path,
            max_wait=30,
            interval=10,
            sleep=lambda seconds: sleeps.append(seconds),
        )

    assert ready is True
    assert missing == []
    assert waited == 20
    assert sleeps == [10, 10]


def test_wait_for_preview_textures_times_out_after_five_minutes(tmp_path):
    sleeps: list[float] = []

    with patch("core.batch_runner._missing_preview_texture_channels", return_value=["basecolor"]):
        ready, missing, waited = _wait_for_preview_textures(
            tmp_path,
            max_wait=300,
            interval=10,
            sleep=lambda seconds: sleeps.append(seconds),
        )

    assert ready is False
    assert missing == ["basecolor"]
    assert waited == 300
    assert len(sleeps) == 30


def test_wait_for_preview_textures_allows_missing_optional_metallic(tmp_path):
    tex_dir = tmp_path / "Textures"
    tex_dir.mkdir()
    (tex_dir / "Mat_BaseColor.png").write_bytes(b"not-empty")

    ready, missing, waited = _wait_for_preview_textures(
        tex_dir,
        max_wait=300,
        interval=10,
        sleep=lambda _seconds: None,
    )

    assert ready is True
    assert missing == []
    assert waited == 0
