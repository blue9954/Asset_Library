"""
tests/test_renderer.py — renderer Mock 테스트
"""
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from PIL import Image

from core.renderer import (
    RendererError, _build_render_cmd, _pick_best_output, render_thumbnail,
    thumbnail_path_for, export_preview_textures, export_basecolor_thumbnail,
    _PREVIEW_RESOLUTION,
)


def test_pick_best_output_base_color(tmp_path):
    _make_real_png(tmp_path / "mat_Roughness.png")
    _make_real_png(tmp_path / "mat_BaseColor.png")
    _make_real_png(tmp_path / "mat_Normal.png")
    best = _pick_best_output(tmp_path)
    assert best.name == "mat_BaseColor.png"


def test_pick_best_output_diffuse(tmp_path):
    _make_real_png(tmp_path / "mat_Diffuse.png")
    best = _pick_best_output(tmp_path)
    assert best.name == "mat_Diffuse.png"


def test_pick_best_output_fallback(tmp_path):
    """Base Color 없으면 첫 번째 PNG."""
    _make_real_png(tmp_path / "mat_Normal.png")
    _make_real_png(tmp_path / "mat_Roughness.png")
    best = _pick_best_output(tmp_path)
    assert best is not None


def test_pick_best_output_skips_truncated_files(tmp_path):
    """잘린(truncated)/0바이트 파일은 건너뛰고 유효한 파일을 반환해야 함."""
    # sbsrender가 생성한 truncated basecolor 파일 (0바이트)
    (tmp_path / "mat_Manhole_Cover_basecolor.png").write_bytes(b"")
    # 정상 파일
    _make_real_png(tmp_path / "mat_Normal.png")
    best = _pick_best_output(tmp_path)
    assert best is not None
    assert best.name == "mat_Normal.png"


def test_pick_best_output_skips_corrupt_png(tmp_path):
    """PNG 헤더가 있지만 실제 데이터가 없는 파일은 건너뛰어야 함."""
    # PNG 시그니처만 있는 손상된 파일
    (tmp_path / "mat_basecolor.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    _make_real_png(tmp_path / "mat_Normal.png")
    best = _pick_best_output(tmp_path)
    assert best.name == "mat_Normal.png"


def test_pick_best_output_empty(tmp_path):
    assert _pick_best_output(tmp_path) is None


def test_build_render_cmd_basic(tmp_path):
    """기본 명령에 필수 옵션이 포함되는지 확인합니다."""
    cmd = _build_render_cmd(
        sbsrender  = Path("sbsrender.exe"),
        sbsar_path = tmp_path / "test.sbsar",
        render_dir = tmp_path,
        resolution = 512,
    )
    assert str(tmp_path / "test.sbsar") in cmd
    assert "--output-format" in cmd
    assert "png" in cmd
    assert "$outputsize@9,9" in " ".join(cmd)
    # sbsrender 미지원 옵션이 포함되지 않아야 함
    assert "--set-mesh" not in cmd
    assert "--set-environment" not in cmd


def test_build_render_cmd_with_usage(tmp_path):
    """usage 지정 시 --input-graph-output-usage 가 포함되는지 확인합니다."""
    cmd = _build_render_cmd(
        sbsrender  = Path("sbsrender.exe"),
        sbsar_path = tmp_path / "test.sbsar",
        render_dir = tmp_path,
        resolution = 512,
        usage      = "baseColor",
    )
    assert "--input-graph-output-usage" in cmd
    assert "baseColor" in cmd


def test_thumbnail_path_for(tmp_path):
    sbs = tmp_path / "Forest_Floor.sbs"
    assert thumbnail_path_for(sbs).name == "Forest_Floor.sbs_preview.png"
    assert thumbnail_path_for(sbs).parent == tmp_path / "thumbnail"

    # output_dir 인자는 무시되고 항상 sbs 옆 thumbnail/ 서브폴더에 저장됨
    custom = tmp_path / "export"
    assert thumbnail_path_for(sbs, custom).parent == tmp_path / "thumbnail"


def _make_real_png(path: Path, size: int = 64) -> None:
    arr = np.random.randint(50, 200, (size, size, 3), dtype=np.uint8)
    Image.fromarray(arr).save(str(path))


def test_render_thumbnail_success(tmp_path):
    """sbsrender 성공 시 output_path 가 생성되어야 함."""
    sbsar  = tmp_path / "test.sbsar"
    sbsar.write_bytes(b"fake")
    output = tmp_path / "test_preview.png"

    def fake_run(cmd, **kwargs):
        # 렌더 결과 PNG 생성 (Base Color)
        render_dir = Path(kwargs.get("capture_output", True) and cmd[cmd.index("--output-path") + 1])
        # --output-path 인자 추출
        idx = cmd.index("--output-path")
        render_dir = Path(cmd[idx + 1])
        _make_real_png(render_dir / "test_basecolor.png")
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        result = render_thumbnail(
            sbsrender  = Path("sbsrender.exe"),
            sbsar_path = sbsar,
            output_path= output,
            resolution = 64,
        )
    assert result == output
    assert output.exists()


def test_render_thumbnail_no_output_raises(tmp_path):
    sbsar  = tmp_path / "test.sbsar"
    sbsar.write_bytes(b"fake")
    output = tmp_path / "test_preview.png"

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stderr="", stdout="")
        with pytest.raises(RendererError):
            render_thumbnail(
                sbsrender  = Path("sbsrender.exe"),
                sbsar_path = sbsar,
                output_path= output,
            )


def test_render_thumbnail_timeout_raises(tmp_path):
    sbsar = tmp_path / "test.sbsar"
    sbsar.write_bytes(b"fake")
    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 1)):
        with pytest.raises(RendererError, match="baseColor 추출 실패"):
            render_thumbnail(Path("sbsrender.exe"), sbsar, tmp_path / "out.png")


# ── textures_dir 우선 사용 테스트 ──────────────────────────────────────────


def test_render_thumbnail_uses_textures_dir_basecolor_2d(tmp_path):
    """textures_dir에 BaseColor가 있고 Blender 없으면 2D 썸네일로 저장해야 함."""
    tex_dir = tmp_path / "Textures"
    tex_dir.mkdir()
    _make_real_png(tex_dir / "Mat_BaseColor.png", 512)

    output = tmp_path / "Mat_preview.png"
    sbsar  = tmp_path / "Mat.sbsar"
    sbsar.write_bytes(b"fake")

    # subprocess.run 이 절대 호출되지 않아야 함 (sbsrender 불필요)
    with patch("subprocess.run") as mock_run:
        render_thumbnail(
            sbsrender    = Path("sbsrender.exe"),
            sbsar_path   = sbsar,
            output_path  = output,
            resolution   = 256,
            textures_dir = tex_dir,
        )
        mock_run.assert_not_called()

    assert output.exists()
    with Image.open(output) as img:
        assert img.size == (256, 256)


def test_render_thumbnail_uses_textures_dir_with_blender(tmp_path):
    """textures_dir + Blender 있으면 render_sphere()를 호출하고 sbsrender는 건너뜀."""
    tex_dir = tmp_path / "Textures"
    tex_dir.mkdir()
    _make_real_png(tex_dir / "Mat_BaseColor.png", 512)
    _make_real_png(tex_dir / "Mat_Normal.png", 512)

    output  = tmp_path / "Mat_preview.png"
    sbsar   = tmp_path / "Mat.sbsar"
    sbsar.write_bytes(b"fake")
    blender = tmp_path / "blender.exe"
    blender.write_bytes(b"fake")

    def fake_render_sphere(**kwargs):
        kwargs["output_path"].parent.mkdir(parents=True, exist_ok=True)
        _make_real_png(kwargs["output_path"], 512)
        return kwargs["output_path"]

    with patch("subprocess.run") as mock_run, \
         patch("core.renderer.render_sphere", side_effect=fake_render_sphere):
        render_thumbnail(
            sbsrender    = Path("sbsrender.exe"),
            sbsar_path   = sbsar,
            output_path  = output,
            resolution   = 512,
            blender      = blender,
            textures_dir = tex_dir,
        )
        mock_run.assert_not_called()

    assert output.exists()


def test_render_thumbnail_textures_dir_empty_falls_back_to_sbsrender(tmp_path):
    """textures_dir가 비어있으면 sbsrender 폴백 경로를 사용해야 함."""
    tex_dir = tmp_path / "Textures"
    tex_dir.mkdir()  # 빈 폴더

    output = tmp_path / "Mat_preview.png"
    sbsar  = tmp_path / "Mat.sbsar"
    sbsar.write_bytes(b"fake")

    def fake_run(cmd, **kwargs):
        idx = cmd.index("--output-path")
        render_dir = Path(cmd[idx + 1])
        _make_real_png(render_dir / "mat_basecolor.png")
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        render_thumbnail(
            sbsrender    = Path("sbsrender.exe"),
            sbsar_path   = sbsar,
            output_path  = output,
            resolution   = 64,
            textures_dir = tex_dir,
        )

    assert output.exists()


def test_render_thumbnail_textures_dir_none_uses_sbsrender(tmp_path):
    """textures_dir=None이면 기존 sbsrender 경로 그대로 동작해야 함."""
    sbsar  = tmp_path / "test.sbsar"
    sbsar.write_bytes(b"fake")
    output = tmp_path / "test_preview.png"

    def fake_run(cmd, **kwargs):
        idx = cmd.index("--output-path")
        _make_real_png(Path(cmd[idx + 1]) / "test_basecolor.png")
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        render_thumbnail(
            sbsrender    = Path("sbsrender.exe"),
            sbsar_path   = sbsar,
            output_path  = output,
            resolution   = 64,
            textures_dir = None,
        )
    assert output.exists()


def test_export_basecolor_thumbnail_exports_512_and_uses_usage(tmp_path):
    sbsar = tmp_path / "Mat.sbsar"
    sbsar.write_bytes(b"fake")
    output = tmp_path / "thumbnail" / "Mat_preview.png"

    seen_usages: list[str] = []

    def fake_run(cmd, **kwargs):
        seen_usages.append(cmd[cmd.index("--input-graph-output-usage") + 1])
        idx = cmd.index("--output-path")
        _make_real_png(Path(cmd[idx + 1]) / "Mat_BaseColor.png", 128)
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        result = export_basecolor_thumbnail(
            sbsrender=Path("sbsrender.exe"),
            sbsar_path=sbsar,
            output_path=output,
            resolution=512,
        )

    assert result == output
    assert seen_usages == ["baseColor"]
    with Image.open(output) as img:
        assert img.size == (512, 512)


def test_export_basecolor_thumbnail_uses_safe_timeout_floor(tmp_path):
    sbsar = tmp_path / "Mat.sbsar"
    sbsar.write_bytes(b"fake")
    output = tmp_path / "thumbnail" / "Mat_preview.png"
    seen_timeouts: list[int] = []

    def fake_run(cmd, **kwargs):
        seen_timeouts.append(kwargs["timeout"])
        idx = cmd.index("--output-path")
        _make_real_png(Path(cmd[idx + 1]) / "Mat_BaseColor.png", 128)
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        export_basecolor_thumbnail(
            sbsrender=Path("sbsrender.exe"),
            sbsar_path=sbsar,
            output_path=output,
            resolution=512,
            timeout=10,
        )

    assert seen_timeouts == [180]


def test_export_basecolor_thumbnail_falls_back_to_forced_full_export(tmp_path):
    sbsar = tmp_path / "Mat.sbsar"
    sbsar.write_bytes(b"fake")
    output = tmp_path / "thumbnail" / "Mat_preview.png"

    commands: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        commands.append(cmd)
        idx = cmd.index("--output-path")
        render_dir = Path(cmd[idx + 1])
        if "--input-graph-output-usage" not in cmd:
            _make_real_png(render_dir / "Mat_BaseColor.png", 128)
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        export_basecolor_thumbnail(
            sbsrender=Path("sbsrender.exe"),
            sbsar_path=sbsar,
            output_path=output,
            resolution=512,
        )

    full_export_cmd = commands[-1]
    assert "--input-graph-output-usage" not in full_export_cmd
    assert "$outputsize@9,9" in " ".join(full_export_cmd)
    with Image.open(output) as img:
        assert img.size == (512, 512)


def test_export_basecolor_thumbnail_keeps_existing_file_on_failure(tmp_path):
    sbsar = tmp_path / "Mat.sbsar"
    sbsar.write_bytes(b"fake")
    output = tmp_path / "Mat_preview.png"
    _make_real_png(output, 32)
    before = output.read_bytes()

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stderr="", stdout="")
        with pytest.raises(RendererError, match="basecolor"):
            export_basecolor_thumbnail(
                sbsrender=Path("sbsrender.exe"),
                sbsar_path=sbsar,
                output_path=output,
                resolution=512,
            )

    assert output.read_bytes() == before


def test_preview_resolution_is_512():
    """_PREVIEW_RESOLUTION 은 512 이어야 함."""
    assert _PREVIEW_RESOLUTION == 512


def test_export_preview_textures_uses_sat_usage_flag(tmp_path):
    """sbsrender 호출마다 --input-graph-output-usage 플래그가 포함되어야 함."""
    sbs_path = tmp_path / "MyMat.sbs"
    sbs_path.write_bytes(b"fake")
    sbsar    = tmp_path / "MyMat.sbsar"
    sbsar.write_bytes(b"fake")

    seen_usages: list[str] = []

    def fake_run(cmd, **kwargs):
        if "--input-graph-output-usage" in cmd:
            seen_usages.append(cmd[cmd.index("--input-graph-output-usage") + 1])
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        export_preview_textures(Path("sbsrender.exe"), sbs_path, sbs_path)

    # 4개 채널 모두 usage 플래그로 호출해야 함
    assert "baseColor" in seen_usages
    assert "normal"    in seen_usages
    assert "roughness" in seen_usages
    assert "metallic"  in seen_usages


def test_export_preview_textures_creates_textures_folder(tmp_path):
    """각 채널을 usage로 렌더해 Textures/ 폴더에 4개 파일을 저장해야 함."""
    sbs_path = tmp_path / "MyMat.sbs"
    sbs_path.write_bytes(b"fake")
    sbsar    = tmp_path / "MyMat.sbsar"
    sbsar.write_bytes(b"fake")

    # usage → 생성할 파일명 매핑 (sbsrender 실제 동작 시뮬레이션)
    _USAGE_FILE = {
        "baseColor": "MyMat_baseColor.png",
        "normal":    "MyMat_normal.png",
        "roughness": "MyMat_roughness.png",
        "metallic":  "MyMat_metallic.png",
    }

    def fake_run(cmd, **kwargs):
        out_dir = Path(cmd[cmd.index("--output-path") + 1])
        if "--input-graph-output-usage" in cmd:
            usage = cmd[cmd.index("--input-graph-output-usage") + 1]
            if usage in _USAGE_FILE:
                _make_real_png(out_dir / _USAGE_FILE[usage], 512)
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        exported = export_preview_textures(Path("sbsrender.exe"), sbsar, sbs_path)

    tex_dir = tmp_path / "Textures"
    assert tex_dir.is_dir()
    assert len(exported) == 4
    names = {p.name for p in exported}
    assert "MyMat_BaseColor.png" in names
    assert "MyMat_Normal.png"    in names
    assert "MyMat_Roughness.png" in names
    assert "MyMat_Metallic.png"  in names


def test_export_preview_textures_output_size_is_512(tmp_path):
    """출력이 이미 512×512 이면 그대로, 다른 크기면 512×512 로 변환해야 함."""
    sbs_path = tmp_path / "MyMat.sbs"
    sbs_path.write_bytes(b"fake")
    sbsar    = tmp_path / "MyMat.sbsar"
    sbsar.write_bytes(b"fake")

    def fake_run(cmd, **kwargs):
        out_dir = Path(cmd[cmd.index("--output-path") + 1])
        if "--input-graph-output-usage" in cmd:
            usage = cmd[cmd.index("--input-graph-output-usage") + 1]
            if usage == "baseColor":
                _make_real_png(out_dir / "MyMat_baseColor.png", 256)  # 작은 크기
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        exported = export_preview_textures(Path("sbsrender.exe"), sbsar, sbs_path)

    bc = next((p for p in exported if "BaseColor" in p.name), None)
    assert bc is not None
    with Image.open(bc) as img:
        assert img.size == (512, 512)


def test_export_preview_textures_usage_fallback(tmp_path):
    """BaseColor: baseColor usage 실패 시 diffuse usage로 폴백해야 함."""
    sbs_path = tmp_path / "MyMat.sbs"
    sbs_path.write_bytes(b"fake")
    sbsar    = tmp_path / "MyMat.sbsar"
    sbsar.write_bytes(b"fake")

    call_usages: list[str] = []

    def fake_run(cmd, **kwargs):
        out_dir = Path(cmd[cmd.index("--output-path") + 1])
        if "--input-graph-output-usage" in cmd:
            usage = cmd[cmd.index("--input-graph-output-usage") + 1]
            call_usages.append(usage)
            if usage == "diffuse":  # baseColor 실패, diffuse만 성공
                _make_real_png(out_dir / "MyMat_diffuse.png", 512)
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        exported = export_preview_textures(Path("sbsrender.exe"), sbsar, sbs_path)

    assert "baseColor" in call_usages   # 먼저 시도
    assert "diffuse"   in call_usages   # 폴백 시도
    assert any("BaseColor" in p.name for p in exported)


def test_export_preview_textures_no_output_returns_empty(tmp_path):
    """sbsrender가 아무 파일도 생성하지 않으면 빈 리스트를 반환해야 함."""
    sbs_path = tmp_path / "MyMat.sbs"
    sbs_path.write_bytes(b"fake")
    sbsar    = tmp_path / "MyMat.sbsar"
    sbsar.write_bytes(b"fake")

    with patch("subprocess.run", return_value=MagicMock(returncode=0, stderr="", stdout="")):
        exported = export_preview_textures(Path("sbsrender.exe"), sbs_path, sbs_path)

    assert exported == []


def test_export_preview_textures_source_is_sbs_not_sbsar(tmp_path):
    """--inputs 인자가 SBS 파일 경로여야 함 (SBSAR 가 아닌 SBS 직접 렌더)."""
    sbs_path = tmp_path / "MyMat.sbs"
    sbs_path.write_bytes(b"fake")
    sbsar    = tmp_path / "MyMat.sbsar"
    sbsar.write_bytes(b"fake")

    inputs_seen: list[str] = []

    def fake_run(cmd, **kwargs):
        if "--inputs" in cmd:
            inputs_seen.append(cmd[cmd.index("--inputs") + 1])
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        export_preview_textures(Path("sbsrender.exe"), sbs_path, sbs_path)

    # 모든 sbsrender 호출에 SBS 경로가 사용되어야 하며 SBSAR는 사용되지 않아야 함
    assert len(inputs_seen) > 0
    for inp in inputs_seen:
        assert inp == str(sbs_path), f"SBSAR가 아닌 SBS 경로여야 함: {inp}"
        assert inp.endswith(".sbs"), f"확장자가 .sbs 여야 함: {inp}"


def test_export_preview_textures_per_channel_separate_calls(tmp_path):
    """채널마다 독립적인 sbsrender 호출이 이뤄져야 함 (SAT usage 방식)."""
    sbs_path = tmp_path / "MyMat.sbs"
    sbs_path.write_bytes(b"fake")
    sbsar    = tmp_path / "MyMat.sbsar"
    sbsar.write_bytes(b"fake")

    call_count = 0

    def fake_run(cmd, **kwargs):
        nonlocal call_count
        if "--input-graph-output-usage" in cmd:
            call_count += 1
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        export_preview_textures(Path("sbsrender.exe"), sbs_path, sbs_path)

    # 4채널 × 최소 1회 = 4회 이상 호출
    assert call_count >= 4
