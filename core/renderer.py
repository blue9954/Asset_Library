"""
core/renderer.py — sbsrender.exe 래퍼 + Blender 2단계 파이프라인

파이프라인:
  1. Blender 있으면: sbsrender(전체) → Blender 3D Sphere 렌더
  2. Blender 없거나 실패하면: sbsrender(baseColor usage) → 2D 썸네일
     ㄴ baseColor 출력이 없으면: sbsrender(전체) → 키워드 매칭으로 선택
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from PIL import Image

from .blender_renderer import (
    BlenderRendererError,
    collect_pbr_textures,
    render_sphere,
)
from .sidecar import preview_path_for
from .writable import make_writable

# basecolor 후보 키워드 (파일명 우선순위 순)
_PRIORITY_KEYWORDS = (
    "basecolor", "base_color", "diffuse", "albedo", "color",
)

_RESOLUTION_LOG2: dict[int, int] = {256: 8, 512: 9, 1024: 10, 2048: 11, 4096: 12}
_MIN_BASECOLOR_EXPORT_TIMEOUT = 180


class RendererError(RuntimeError):
    """렌더링 실패 시 발생합니다."""


# ──────────────────────────────────────────────────
# 내부 유틸리티
# ──────────────────────────────────────────────────
def _is_valid_image(path: Path) -> bool:
    """Pillow로 완전히 읽을 수 있는 이미지인지 확인합니다 (잘린 파일 제외)."""
    if path.stat().st_size == 0:
        return False
    try:
        with Image.open(path) as img:
            img.load()
        return True
    except Exception:
        return False


def _pick_best_output(render_dir: Path) -> Path | None:
    """렌더 결과 PNG 중 basecolor로 가장 적합한 유효 파일을 반환합니다."""
    png_files = [f for f in sorted(render_dir.glob("*.png")) if _is_valid_image(f)]
    if not png_files:
        return None
    lower_map = {f: f.stem.lower() for f in png_files}
    for keyword in _PRIORITY_KEYWORDS:
        for f, name in lower_map.items():
            if keyword in name:
                return f
    return png_files[0]


def _build_render_cmd(
    sbsrender: Path,
    sbsar_path: Path,
    render_dir: Path,
    resolution: int,
    usage: str = "",
    force_size: bool = True,
) -> list[str]:
    cmd = [
        str(sbsrender), "render",
        "--inputs",        str(sbsar_path),
        "--output-path",   str(render_dir),
        "--output-format", "png",
    ]
    if force_size:
        size_log2 = _RESOLUTION_LOG2.get(resolution, 9)
        cmd += ["--set-value", f"$outputsize@{size_log2},{size_log2}"]
    if usage:
        cmd += ["--input-graph-output-usage", usage]
    return cmd


def _run_render(
    sbsrender: Path,
    sbsar_path: Path,
    render_dir: Path,
    resolution: int,
    timeout: int,
    usage: str = "",
    force_size: bool = True,
) -> subprocess.CompletedProcess:
    cmd = _build_render_cmd(sbsrender, sbsar_path, render_dir, resolution, usage, force_size)
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RendererError(
            f"sbsrender 타임아웃 ({timeout}s): {sbsar_path.name}"
        ) from exc
    except OSError as exc:
        raise RendererError(f"sbsrender 실행 실패: {exc}") from exc


def _save_as_thumbnail(src: Path, output_path: Path, resolution: int) -> None:
    """src 이미지를 resolution 크기로 리사이즈해 output_path에 저장합니다."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with Image.open(src) as img:
            img = img.convert("RGB")
            img = img.resize((resolution, resolution), Image.LANCZOS)
            make_writable(output_path)
            img.save(str(output_path), "PNG")
    except (OSError, SyntaxError) as exc:
        raise RendererError(f"이미지 변환 실패 ({src.name}): {exc}") from exc


_BASECOLOR_USAGES = ("baseColor", "diffuse", "albedo", "basecolor")

# SAT --input-graph-output-usage 채널 정의:
# (출력 파일명 접미사, sbsrender usage 후보 목록 — 앞에서부터 순서대로 시도)
_SAT_CHANNEL_USAGES: list[tuple[str, tuple[str, ...]]] = [
    ("BaseColor", ("baseColor", "diffuse", "albedo")),
    ("Normal",    ("normal",)),
    ("Roughness", ("roughness",)),
    ("Metallic",  ("metallic",)),
]

_PREVIEW_RESOLUTION = 512

_TEXTURE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".bmp", ".exr")


def find_basecolor_in_folder(folder: Path) -> Path | None:
    """폴더 내 basecolor/diffuse 계열 텍스처 파일을 찾아 반환합니다."""
    candidates: list[Path] = []
    for ext in _TEXTURE_EXTENSIONS:
        candidates.extend(folder.glob(f"*{ext}"))
    if not candidates:
        return None
    lower_map = {f: f.stem.lower() for f in candidates}
    for keyword in _PRIORITY_KEYWORDS:
        for f, name in lower_map.items():
            if keyword in name:
                return f
    return candidates[0]


def make_thumbnail_from_texture(src: Path, output_path: Path, resolution: int) -> Path:
    """기존 텍스처 파일을 리사이즈해 썸네일로 저장합니다."""
    _save_as_thumbnail(src, output_path, resolution)
    return output_path


def export_basecolor_thumbnail(
    sbsrender:   Path,
    sbsar_path:  Path,
    output_path: Path,
    resolution:  int = 512,
    timeout:     int = 120,
) -> Path:
    """
    Export only the SBSAR baseColor-style output as a thumbnail.

    This is the explicit 2D thumbnail path: it does not fall back to the 3D
    render pipeline, and it leaves the previous thumbnail untouched on failure.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    timeout = max(timeout, _MIN_BASECOLOR_EXPORT_TIMEOUT)
    with tempfile.TemporaryDirectory() as tmp:
        render_dir = Path(tmp)
        best: Path | None = None

        for usage in _BASECOLOR_USAGES:
            usage_dir = render_dir / usage
            usage_dir.mkdir(exist_ok=True)
            try:
                _run_render(
                    sbsrender,
                    sbsar_path,
                    usage_dir,
                    resolution,
                    timeout,
                    usage=usage,
                )
            except RendererError:
                continue
            best = _pick_best_output(usage_dir)
            if best is not None:
                break

        if best is None:
            all_outputs_dir = render_dir / "all_outputs"
            all_outputs_dir.mkdir(exist_ok=True)
            try:
                _run_render(
                    sbsrender,
                    sbsar_path,
                    all_outputs_dir,
                    resolution,
                    timeout,
                    force_size=True,
                )
            except RendererError:
                pass
            best = _pick_best_output(all_outputs_dir)

        if best is None:
            raise RendererError(
                "basecolor 출력을 찾을 수 없어 2D 썸네일을 생성할 수 없습니다."
            )

        tmp_output = output_path.with_name(f".{output_path.stem}.tmp{output_path.suffix}")
        try:
            _save_as_thumbnail(best, tmp_output, resolution)
            tmp_output.replace(output_path)
        finally:
            if tmp_output.exists():
                try:
                    tmp_output.unlink()
                except OSError:
                    pass
    return output_path


def _extract_basecolor_thumbnail(
    sbsrender:   Path,
    sbsar_path:  Path,
    output_path: Path,
    resolution:  int,
    timeout:     int,
) -> None:
    """
    sbsrender로 baseColor를 추출해 output_path에 저장합니다.

    1차: usage 키워드 순서대로 명시적 추출 시도 (returncode 무관, 파일 생성 여부 확인)
    2차: usage 없이 전체 렌더 (returncode 무관)
    3차: 렌더 디렉터리에 누적된 파일 중 가장 적합한 파일 선택
    """
    with tempfile.TemporaryDirectory() as tmp:
        render_dir = Path(tmp)
        best: Path | None = None

        # 1차 시도: usage 지정 — returncode 무관하게 파일 생성 여부만 확인
        for usage in _BASECOLOR_USAGES:
            try:
                _run_render(sbsrender, sbsar_path, render_dir,
                            resolution, timeout, usage=usage)
            except RendererError:
                pass  # 타임아웃 등 → 다음 usage 시도
            best = _pick_best_output(render_dir)
            if best is not None:
                break

        # 2차 시도: usage 없이 전체 렌더
        if best is None:
            try:
                _run_render(sbsrender, sbsar_path, render_dir,
                            resolution, timeout)
            except RendererError:
                pass
            best = _pick_best_output(render_dir)

        # 3차 시도: --set-value 해상도 강제 없이 기본 렌더
        # (일부 sbsar는 outputsize 강제 설정 시 출력을 거부함)
        if best is None:
            try:
                _run_render(sbsrender, sbsar_path, render_dir,
                            resolution, timeout, force_size=False)
            except RendererError:
                pass
            best = _pick_best_output(render_dir)

        if best is None:
            raise RendererError(
                "baseColor 추출 실패: sbsrender가 출력을 생성하지 못했습니다."
            )

        _save_as_thumbnail(best, output_path, resolution)


# ──────────────────────────────────────────────────
# 공개 API
# ──────────────────────────────────────────────────
def render_thumbnail(
    sbsrender:    Path,
    sbsar_path:   Path,
    output_path:  Path,
    resolution:   int        = 512,
    tessellation: int        = 4,           # API 호환성 유지 (미사용)
    exposure:     float      = 0.0,
    sphere_obj:   Path | None = None,       # API 호환성 유지 (미사용)
    hdr_path:     Path | None = None,       # API 호환성 유지 (미사용)
    blender:      Path | None = None,
    blend_file:   Path | None = None,
    timeout:      int        = 120,
    textures_dir: Path | None = None,
) -> Path:
    """
    SBSAR → PNG 썸네일 생성.

    textures_dir が指定されている場合、そのフォルダの PBR テクスチャを優先使用します。
    textures_dir 우선 시도 순서:
      0-a. textures_dir + Blender → 3D Sphere
      0-b. textures_dir + BaseColor → 2D 썸네일
    textures_dir 가 없거나 비어있으면 sbsrender 경로로 폴백:
      1.   Blender 있으면 sbsrender(전체) → Blender 3D Sphere
      2.   sbsrender(baseColor) → 2D 썸네일

    Returns
    -------
    Path
        저장된 PNG 경로 (= output_path)

    Raises
    ------
    RendererError
        sbsrender 실행 실패 또는 출력 PNG 없음
    """
    # ── 0. Textures/ 폴더 우선 사용 ───────────────────
    if textures_dir is not None and textures_dir.is_dir():
        textures = collect_pbr_textures(textures_dir)
        if textures.has_any():
            # 0-a. Blender PBR Sphere
            if blender is not None:
                try:
                    render_sphere(
                        blender      = blender,
                        textures     = textures,
                        output_path  = output_path,
                        blend_file   = blend_file,
                        resolution   = resolution,
                        exposure     = exposure,
                        timeout      = timeout * 3,
                    )
                    return output_path
                except BlenderRendererError:
                    pass  # Blender 실패 → 2D 폴백
            # 0-b. BaseColor 2D 썸네일
            if textures.basecolor is not None:
                _save_as_thumbnail(textures.basecolor, output_path, resolution)
                return output_path

    # ── 1. Blender 3D 렌더 시도 (sbsrender 경로) ──────
    if blender is not None:
        with tempfile.TemporaryDirectory() as tmp:
            render_dir = Path(tmp)
            try:
                result = _run_render(sbsrender, sbsar_path, render_dir,
                                     resolution, timeout)
                blender_ok = result.returncode == 0
            except RendererError:
                blender_ok = False

            if blender_ok:
                textures = collect_pbr_textures(render_dir)
                if textures.has_any():
                    try:
                        render_sphere(
                            blender      = blender,
                            textures     = textures,
                            output_path  = output_path,
                            blend_file   = blend_file,
                            resolution   = resolution,
                            exposure     = exposure,
                            timeout      = timeout * 3,
                        )
                        return output_path
                    except BlenderRendererError:
                        pass  # Blender 실패 → basecolor 폴백

    # ── 2. basecolor 폴백 ──────────────────────────────
    _extract_basecolor_thumbnail(sbsrender, sbsar_path, output_path, resolution, timeout)
    return output_path


def export_all_textures(
    sbsrender:  Path,
    sbsar_path: Path,
    output_dir: Path,
    resolution: int = 1024,
    timeout:    int = 120,
) -> list[Path]:
    """
    SBSAR의 모든 출력 채널을 PNG 파일로 내보냅니다.

    sbsrender 가 SBSAR 내부 잠금 설정으로 --set-value $outputsize 를 무시하는 경우에도
    최종 파일이 요청 해상도와 일치하도록 Pillow 후처리 리사이즈를 적용합니다.

    Returns
    -------
    list[Path]
        내보낸 PNG 파일 목록 (알파벳 정렬)

    Raises
    ------
    RendererError
        sbsrender 실행 실패 또는 출력 파일 없음
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    make_writable(*output_dir.glob("*.png"))
    result = _run_render(sbsrender, sbsar_path, output_dir, resolution, timeout)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise RendererError(f"텍스처 내보내기 실패 (code {result.returncode}): {detail}")
    exported = sorted(f for f in output_dir.glob("*.png") if _is_valid_image(f))
    if not exported:
        raise RendererError("내보낸 텍스처가 없습니다. SBSAR 출력 채널을 확인하세요.")

    # sbsrender 가 $outputsize 를 무시하는 경우를 대비한 후처리 리사이즈
    for f in exported:
        try:
            with Image.open(f) as img:
                w, h = img.size
                if w != resolution or h != resolution:
                    mode = img.mode if img.mode in ("RGB", "RGBA", "L") else "RGB"
                    resized = img.convert(mode).resize(
                        (resolution, resolution), Image.LANCZOS
                    )
                    resized.save(str(f), "PNG")
        except Exception:
            pass   # 리사이즈 실패 시 원본 그대로 유지

    return exported


def thumbnail_path_for(sbs_path: Path, output_dir: Path | None = None) -> Path:
    """SBS 파일에 대응하는 썸네일 경로를 반환합니다 (thumbnail/ 서브폴더)."""
    return preview_path_for(sbs_path)


def _save_channel(src: Path, dest: Path) -> None:
    """src를 _PREVIEW_RESOLUTION 크기 RGB PNG로 변환해 dest에 저장합니다."""
    try:
        with Image.open(src) as img:
            img = img.convert("RGB")
            if img.size != (_PREVIEW_RESOLUTION, _PREVIEW_RESOLUTION):
                img = img.resize((_PREVIEW_RESOLUTION, _PREVIEW_RESOLUTION), Image.LANCZOS)
            make_writable(dest)
            img.save(str(dest), "PNG")
    except (OSError, SyntaxError) as exc:
        raise RendererError(f"채널 이미지 저장 실패 ({src.name}): {exc}") from exc


def export_preview_textures(
    sbsrender:   Path,
    source_path: Path,
    sbs_path:    Path,
    timeout:     int = 120,
) -> list[Path]:
    """
    Substance Automation Toolkit(sbsrender)으로 SBS/SBSAR 파일을 직접 열어
    usage 기반 채널 필터링 후 Textures/ 폴더에 512×512 PNG로 저장합니다.

    source_path 에 .sbs 를 넘기면 sbsrender 가 SD 엔진을 통해 직접 렌더링하며,
    .sbsar 를 넘기면 컴파일된 파일에서 렌더링합니다.

    채널 / usage 후보 (SAT --input-graph-output-usage):
      BaseColor → baseColor, diffuse, albedo
      Normal    → normal
      Roughness → roughness
      Metallic  → metallic

    각 채널마다 usage 후보를 순서대로 시도하고, 출력이 생성된 첫 usage에서
    멈춥니다. 모든 usage가 실패하면 해당 채널은 건너뜁니다.

    Parameters
    ----------
    sbsrender : Path
        sbsrender 실행 파일 경로 (SD 또는 3D Sampler)
    source_path : Path
        렌더링할 .sbs 또는 .sbsar 파일 경로
    sbs_path : Path
        출력 폴더(Textures/) 위치 기준 및 파일명 접두사에 사용할 SBS 경로
    timeout : int
        채널당 sbsrender 타임아웃 (초)

    Returns
    -------
    list[Path]
        저장된 파일 목록 (성공한 채널만)
        경로 형식: <sbs_path.parent>/Textures/<stem>_<ChannelName>.png
    """
    textures_dir = sbs_path.parent / "Textures"
    textures_dir.mkdir(exist_ok=True)

    size_log2 = _RESOLUTION_LOG2.get(_PREVIEW_RESOLUTION, 9)
    exported: list[Path] = []

    for channel_name, usages in _SAT_CHANNEL_USAGES:
        dest = textures_dir / f"{sbs_path.stem}_{channel_name}.png"

        for usage in usages:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_dir = Path(tmp)
                cmd = [
                    str(sbsrender), "render",
                    "--inputs",                   str(source_path),
                    "--output-path",              str(tmp_dir),
                    "--output-format",            "png",
                    "--set-value",                f"$outputsize@{size_log2},{size_log2}",
                    "--input-graph-output-usage", usage,
                ]
                try:
                    subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=timeout,
                        shell=False,
                    )
                except (subprocess.TimeoutExpired, OSError):
                    continue

                pngs = [f for f in tmp_dir.glob("*.png") if f.stat().st_size > 0]
                if not pngs:
                    continue

                try:
                    _save_channel(pngs[0], dest)
                    exported.append(dest)
                except RendererError:
                    continue  # 이미지 저장 실패 → 다음 usage 시도

                break  # 이 채널 성공 → 다음 채널로

    return exported
