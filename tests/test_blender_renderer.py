"""
tests/test_blender_renderer.py — blender_renderer / blender_finder 단위 테스트
"""
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.blender_renderer import (
    BlenderRendererError,
    PBRTextures,
    _build_blender_cmd,
    collect_pbr_textures,
    render_sphere,
)


# ──────────────────────────────────────────────────
# collect_pbr_textures — 채널 분류
# ──────────────────────────────────────────────────
class TestCollectPbrTextures:
    def test_basecolor_keyword(self, tmp_path):
        (tmp_path / "mat_BaseColor.png").write_bytes(b"x")
        (tmp_path / "mat_Normal.png").write_bytes(b"x")
        (tmp_path / "mat_Roughness.png").write_bytes(b"x")
        (tmp_path / "mat_Metallic.png").write_bytes(b"x")
        t = collect_pbr_textures(tmp_path)
        assert t.basecolor.name == "mat_BaseColor.png"
        assert t.normal.name    == "mat_Normal.png"
        assert t.roughness.name == "mat_Roughness.png"
        assert t.metallic.name  == "mat_Metallic.png"

    def test_albedo_fallback(self, tmp_path):
        """basecolor 키워드 없으면 albedo 를 사용합니다."""
        (tmp_path / "mat_Albedo.png").write_bytes(b"x")
        t = collect_pbr_textures(tmp_path)
        assert t.basecolor.name == "mat_Albedo.png"

    def test_diffuse_fallback(self, tmp_path):
        """albedo 도 없으면 diffuse 를 사용합니다."""
        (tmp_path / "mat_Diffuse.png").write_bytes(b"x")
        t = collect_pbr_textures(tmp_path)
        assert t.basecolor.name == "mat_Diffuse.png"

    def test_basecolor_beats_albedo(self, tmp_path):
        """basecolor 와 albedo 동시 존재 시 basecolor 우선."""
        (tmp_path / "mat_BaseColor.png").write_bytes(b"x")
        (tmp_path / "mat_Albedo.png").write_bytes(b"x")
        t = collect_pbr_textures(tmp_path)
        assert t.basecolor.name == "mat_BaseColor.png"

    def test_missing_channels_are_none(self, tmp_path):
        (tmp_path / "mat_BaseColor.png").write_bytes(b"x")
        t = collect_pbr_textures(tmp_path)
        assert t.basecolor is not None
        assert t.normal    is None
        assert t.roughness is None
        assert t.metallic  is None

    def test_empty_directory(self, tmp_path):
        t = collect_pbr_textures(tmp_path)
        assert not t.has_any()

    def test_has_any_true(self, tmp_path):
        (tmp_path / "mat_Normal.png").write_bytes(b"x")
        assert collect_pbr_textures(tmp_path).has_any()

    def test_nrm_keyword(self, tmp_path):
        (tmp_path / "mat_Nrm.png").write_bytes(b"x")
        t = collect_pbr_textures(tmp_path)
        assert t.normal.name == "mat_Nrm.png"

    def test_rough_keyword(self, tmp_path):
        (tmp_path / "mat_Rough.png").write_bytes(b"x")
        t = collect_pbr_textures(tmp_path)
        assert t.roughness.name == "mat_Rough.png"

    def test_metal_keyword(self, tmp_path):
        (tmp_path / "mat_Metal.png").write_bytes(b"x")
        t = collect_pbr_textures(tmp_path)
        assert t.metallic.name == "mat_Metal.png"


# ──────────────────────────────────────────────────
# _build_blender_cmd — 커맨드 구성
# ──────────────────────────────────────────────────
class TestBuildBlenderCmd:
    def _textures(self, tmp_path) -> PBRTextures:
        bc = tmp_path / "basecolor.png"
        nm = tmp_path / "normal.png"
        rg = tmp_path / "roughness.png"
        mt = tmp_path / "metallic.png"
        for p in (bc, nm, rg, mt):
            p.write_bytes(b"x")
        return PBRTextures(basecolor=bc, normal=nm, roughness=rg, metallic=mt)

    def test_required_flags_present(self, tmp_path):
        tex = self._textures(tmp_path)
        cmd = _build_blender_cmd(
            blender    = Path("blender.exe"),
            blend_file = tmp_path / "scene.blend",
            script     = tmp_path / "script.py",
            textures   = tex,
            output     = tmp_path / "out.png",
            resolution = 512,
            exposure   = 0.0,
        )
        assert "blender.exe" in cmd[0]
        assert "--background" in cmd
        assert "--python" in cmd
        assert "--" in cmd
        assert "--output" in cmd
        assert "--resolution" in cmd
        assert "512" in cmd

    def test_texture_flags_present(self, tmp_path):
        tex = self._textures(tmp_path)
        cmd = _build_blender_cmd(
            blender    = Path("blender.exe"),
            blend_file = tmp_path / "scene.blend",
            script     = tmp_path / "script.py",
            textures   = tex,
            output     = tmp_path / "out.png",
            resolution = 512,
            exposure   = 0.0,
        )
        assert "--albedo"    in cmd
        assert "--normal"    in cmd
        assert "--roughness" in cmd
        assert "--metallic"  in cmd

    def test_missing_textures_not_in_cmd(self, tmp_path):
        tex = PBRTextures()   # 모두 None
        cmd = _build_blender_cmd(
            blender    = Path("blender.exe"),
            blend_file = tmp_path / "scene.blend",
            script     = tmp_path / "script.py",
            textures   = tex,
            output     = tmp_path / "out.png",
            resolution = 512,
            exposure   = 0.0,
        )
        assert "--albedo"    not in cmd
        assert "--normal"    not in cmd
        assert "--roughness" not in cmd
        assert "--metallic"  not in cmd

    def test_exposure_in_cmd(self, tmp_path):
        tex = PBRTextures()
        cmd = _build_blender_cmd(
            blender    = Path("blender.exe"),
            blend_file = tmp_path / "scene.blend",
            script     = tmp_path / "script.py",
            textures   = tex,
            output     = tmp_path / "out.png",
            resolution = 512,
            exposure   = 1.5,
        )
        assert "--exposure" in cmd
        idx = cmd.index("--exposure")
        assert cmd[idx + 1] == "1.5"


# ──────────────────────────────────────────────────
# render_sphere — subprocess 모킹
# ──────────────────────────────────────────────────
class TestRenderSphere:
    def _make_fake_blender(self, tmp_path: Path) -> Path:
        exe = tmp_path / "blender.exe"
        exe.write_bytes(b"")
        return exe

    def _make_fake_blend(self, tmp_path: Path) -> Path:
        blend = tmp_path / "Render_Sphere.blend"
        blend.write_bytes(b"")
        return blend

    def _make_fake_script(self, tmp_path: Path) -> Path:
        script = tmp_path / "render_sphere_script.py"
        script.write_bytes(b"")
        return script

    def test_success(self, tmp_path):
        exe    = self._make_fake_blender(tmp_path)
        blend  = self._make_fake_blend(tmp_path)
        script = self._make_fake_script(tmp_path)
        output = tmp_path / "out.png"
        tex    = PBRTextures()

        def fake_run(cmd, **_kwargs):
            output.write_bytes(b"PNG")
            return MagicMock(returncode=0, stderr="", stdout="")

        with patch("core.blender_renderer._BUNDLE_BLEND",  blend), \
             patch("core.blender_renderer._BUNDLE_SCRIPT", script), \
             patch("subprocess.run", side_effect=fake_run):
            result = render_sphere(blender=exe, textures=tex, output_path=output, timeout=30)

        assert result == output
        assert output.exists()

    def test_nonzero_returncode_raises(self, tmp_path):
        exe    = self._make_fake_blender(tmp_path)
        blend  = self._make_fake_blend(tmp_path)
        script = self._make_fake_script(tmp_path)
        output = tmp_path / "out.png"

        with patch("core.blender_renderer._BUNDLE_BLEND",  blend), \
             patch("core.blender_renderer._BUNDLE_SCRIPT", script), \
             patch("subprocess.run", return_value=MagicMock(returncode=1, stderr="err", stdout="")):
            with pytest.raises(BlenderRendererError, match="Blender 오류"):
                render_sphere(blender=exe, textures=PBRTextures(), output_path=output, timeout=30)

    def test_output_not_created_raises(self, tmp_path):
        exe    = self._make_fake_blender(tmp_path)
        blend  = self._make_fake_blend(tmp_path)
        script = self._make_fake_script(tmp_path)
        output = tmp_path / "out.png"

        with patch("core.blender_renderer._BUNDLE_BLEND",  blend), \
             patch("core.blender_renderer._BUNDLE_SCRIPT", script), \
             patch("subprocess.run", return_value=MagicMock(returncode=0, stderr="", stdout="")):
            with pytest.raises(BlenderRendererError, match="출력 파일 없음"):
                render_sphere(blender=exe, textures=PBRTextures(), output_path=output, timeout=30)

    def test_timeout_raises(self, tmp_path):
        exe    = self._make_fake_blender(tmp_path)
        blend  = self._make_fake_blend(tmp_path)
        script = self._make_fake_script(tmp_path)
        output = tmp_path / "out.png"

        with patch("core.blender_renderer._BUNDLE_BLEND",  blend), \
             patch("core.blender_renderer._BUNDLE_SCRIPT", script), \
             patch("subprocess.run", side_effect=subprocess.TimeoutExpired("blender", 30)):
            with pytest.raises(BlenderRendererError, match="타임아웃"):
                render_sphere(blender=exe, textures=PBRTextures(), output_path=output, timeout=30)

    def test_missing_blender_exe_raises(self, tmp_path):
        exe    = tmp_path / "nonexistent_blender.exe"
        output = tmp_path / "out.png"

        with pytest.raises(BlenderRendererError, match="blender 실행 파일"):
            render_sphere(blender=exe, textures=PBRTextures(), output_path=output)

    def test_missing_blend_file_raises(self, tmp_path):
        exe   = self._make_fake_blender(tmp_path)
        blend = tmp_path / "missing.blend"
        output = tmp_path / "out.png"

        with pytest.raises(BlenderRendererError, match=".blend"):
            render_sphere(blender=exe, textures=PBRTextures(), output_path=output, blend_file=blend)
