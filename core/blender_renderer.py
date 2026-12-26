"""
core/blender_renderer.py — Blender 헤드리스 PBR Sphere 렌더링 래퍼

파이프라인:
  sbsrender 출력 디렉토리
    → collect_pbr_textures()   : PNG 파일을 채널(basecolor/normal/roughness/metallic)로 분류
    → render_sphere()          : Blender --background 로 3D Sphere 썸네일 렌더링
    → output_path (PNG)
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from .writable import make_writable

# ──────────────────────────────────────────────────
# PBR 채널별 파일명 키워드 (우선순위 순)
# ──────────────────────────────────────────────────
_CHANNEL_KEYWORDS: dict[str, tuple[str, ...]] = {
    "basecolor": ("basecolor", "base_color", "albedo", "diffuse", "color"),
    "normal":    ("normal", "nrm", "nor"),
    "roughness": ("roughness", "rough"),
    "metallic":  ("metallic", "metal"),
}

# 번들 파일 경로
_BUNDLE_BLEND  = Path(__file__).parent.parent / "Blender" / "Render_Sphere.blend"
_BUNDLE_SCRIPT = Path(__file__).parent.parent / "Blender" / "render_sphere_script.py"


# ──────────────────────────────────────────────────
# 오류
# ──────────────────────────────────────────────────
class BlenderRendererError(RuntimeError):
    """Blender 렌더링 실패 시 발생합니다."""


# ──────────────────────────────────────────────────
# PBR 텍스처 묶음
# ──────────────────────────────────────────────────
@dataclass(frozen=True)
class PBRTextures:
    basecolor: Path | None = None
    normal:    Path | None = None
    roughness: Path | None = None
    metallic:  Path | None = None

    def has_any(self) -> bool:
        return any([self.basecolor, self.normal, self.roughness, self.metallic])


# ──────────────────────────────────────────────────
# PBR 텍스처 수집
# ──────────────────────────────────────────────────
def collect_pbr_textures(render_dir: Path) -> PBRTextures:
    """
    디렉토리의 PNG 파일을 PBR 채널별로 분류합니다.

    basecolor 우선순위: basecolor → base_color → albedo → diffuse → color
    각 채널에서 첫 번째로 키워드가 일치하는 파일을 반환합니다.
    """
    png_files = sorted(render_dir.glob("*.png"))
    found: dict[str, Path | None] = {ch: None for ch in _CHANNEL_KEYWORDS}

    for channel, keywords in _CHANNEL_KEYWORDS.items():
        for keyword in keywords:
            for f in png_files:
                if keyword in f.stem.lower():
                    found[channel] = f
                    break
            if found[channel]:
                break

    return PBRTextures(
        basecolor = found["basecolor"],
        normal    = found["normal"],
        roughness = found["roughness"],
        metallic  = found["metallic"],
    )


# ──────────────────────────────────────────────────
# Blender 커맨드 구성
# ──────────────────────────────────────────────────
def _build_blender_cmd(
    blender:    Path,
    blend_file: Path,
    script:     Path,
    textures:   PBRTextures,
    output:     Path,
    resolution: int,
    exposure:   float,
) -> list[str]:
    """
    blender <blend> --background --python <script> -- [텍스처 인자...] 형식의 명령을 구성합니다.
    """
    cmd: list[str] = [
        str(blender),
        str(blend_file),
        "--background",
        "--python", str(script),
        "--",
        "--output",     str(output),
        "--resolution", str(resolution),
        "--exposure",   str(exposure),
    ]
    if textures.basecolor:
        cmd += ["--albedo",    str(textures.basecolor)]
    if textures.normal:
        cmd += ["--normal",    str(textures.normal)]
    if textures.roughness:
        cmd += ["--roughness", str(textures.roughness)]
    if textures.metallic:
        cmd += ["--metallic",  str(textures.metallic)]
    return cmd


# ──────────────────────────────────────────────────
# 공개 API
# ──────────────────────────────────────────────────
def render_sphere(
    blender:     Path,
    textures:    PBRTextures,
    output_path: Path,
    blend_file:  Path | None = None,
    resolution:  int   = 512,
    exposure:    float = 0.0,
    timeout:     int   = 300,
) -> Path:
    """
    Blender 헤드리스 모드로 PBR Sphere 썸네일을 렌더링합니다.

    Parameters
    ----------
    blender : Path
        blender 실행 파일 경로
    textures : PBRTextures
        sbsrender 출력에서 수집한 PBR 텍스처 경로 묶음
    output_path : Path
        저장할 PNG 경로
    blend_file : Path | None
        사용할 .blend 파일. None 이면 번들 Render_Sphere.blend 사용.
    resolution : int
        렌더 해상도 (정방형, px)
    exposure : float
        노출 보정값 (EV)
    timeout : int
        Blender 프로세스 타임아웃 (초)

    Returns
    -------
    Path
        저장된 PNG 경로 (= output_path)

    Raises
    ------
    BlenderRendererError
        Blender 실행 실패, 타임아웃, 출력 파일 미생성 시
    """
    blend  = blend_file or _BUNDLE_BLEND
    script = _BUNDLE_SCRIPT

    for label, path in (("blender 실행 파일", blender), (".blend 파일", blend), ("렌더 스크립트", script)):
        if not path.exists():
            raise BlenderRendererError(f"{label}을 찾을 수 없습니다: {path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    make_writable(output_path)
    cmd = _build_blender_cmd(blender, blend, script, textures, output_path, resolution, exposure)

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise BlenderRendererError(f"Blender 타임아웃 ({timeout}s)") from exc
    except OSError as exc:
        raise BlenderRendererError(f"Blender 실행 실패: {exc}") from exc

    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[-500:]
        raise BlenderRendererError(
            f"Blender 오류 (code {result.returncode}): {detail}"
        )

    if not output_path.exists():
        detail = (result.stderr or result.stdout).strip()[-500:]
        raise BlenderRendererError(f"Blender 렌더 후 출력 파일 없음: {detail}")

    return output_path
