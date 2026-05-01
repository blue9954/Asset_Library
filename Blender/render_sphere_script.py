"""
Blender/render_sphere_script.py — Blender 헤드리스 PBR Sphere 렌더링 스크립트

이 스크립트는 Blender 내부 Python 환경에서 실행됩니다.
직접 실행하지 마세요.

호출 방식:
    blender Render_Sphere.blend --background --python render_sphere_script.py -- \
        --albedo    <path>   \
        --normal    <path>   \
        --roughness <path>   \
        --metallic  <path>   \
        --output    <path>   \
        --resolution <int>   \
        --exposure   <float>
"""
import argparse
import sys
from pathlib import Path

import bpy


# ──────────────────────────────────────────────────
# 인자 파싱 (Blender 고유 인자는 "--" 이후에 위치)
# ──────────────────────────────────────────────────
def _parse_args() -> argparse.Namespace:
    try:
        sep = sys.argv.index("--")
        script_args = sys.argv[sep + 1:]
    except ValueError:
        script_args = []

    parser = argparse.ArgumentParser(prog="render_sphere_script")
    parser.add_argument("--albedo",     default="", help="Base Color / Albedo / Diffuse 텍스처 경로")
    parser.add_argument("--normal",     default="", help="Normal Map 텍스처 경로")
    parser.add_argument("--roughness",  default="", help="Roughness 텍스처 경로")
    parser.add_argument("--metallic",   default="", help="Metallic 텍스처 경로")
    parser.add_argument("--output",     required=True, help="출력 PNG 경로")
    parser.add_argument("--resolution", type=int,   default=512,  help="렌더 해상도 (정방형)")
    parser.add_argument("--exposure",   type=float, default=0.0,  help="노출 (EV)")
    return parser.parse_args(script_args)


# ──────────────────────────────────────────────────
# 이미지 로드
# ──────────────────────────────────────────────────
def _load_image(path: str, colorspace: str) -> "bpy.types.Image | None":
    if not path:
        return None
    p = Path(path)
    if not p.exists():
        print(f"[SD Library] 경고: 텍스처 파일 없음 — {path}")
        return None
    img = bpy.data.images.load(str(p), check_existing=True)
    img.colorspace_settings.name = colorspace
    return img


# ──────────────────────────────────────────────────
# PBR 머티리얼 구성
# ──────────────────────────────────────────────────
def _build_pbr_material(
    albedo_img:    "bpy.types.Image | None",
    normal_img:    "bpy.types.Image | None",
    roughness_img: "bpy.types.Image | None",
    metallic_img:  "bpy.types.Image | None",
) -> "bpy.types.Material":
    mat_name = "SD_PBR_Material"
    mat = bpy.data.materials.get(mat_name) or bpy.data.materials.new(mat_name)
    mat.use_nodes = True

    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    out  = nodes.new("ShaderNodeOutputMaterial")
    bsdf = nodes.new("ShaderNodeBsdfPrincipled")
    out.location  = (500, 0)
    bsdf.location = (100, 0)
    links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    tex_x = -400

    if albedo_img:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image    = albedo_img
        tex.location = (tex_x, 400)
        tex.image.colorspace_settings.name = "sRGB"
        links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])

    if normal_img:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image    = normal_img
        tex.location = (tex_x - 300, -300)
        nmap = nodes.new("ShaderNodeNormalMap")
        nmap.location = (tex_x, -300)
        links.new(tex.outputs["Color"], nmap.inputs["Color"])
        links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

    if roughness_img:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image    = roughness_img
        tex.location = (tex_x, 100)
        links.new(tex.outputs["Color"], bsdf.inputs["Roughness"])

    if metallic_img:
        tex = nodes.new("ShaderNodeTexImage")
        tex.image    = metallic_img
        tex.location = (tex_x, -100)
        links.new(tex.outputs["Color"], bsdf.inputs["Metallic"])

    return mat


# ──────────────────────────────────────────────────
# Sphere 오브젝트 탐색
# ──────────────────────────────────────────────────
def _find_sphere(scene: "bpy.types.Scene") -> "bpy.types.Object | None":
    # "sphere" / "ball" 이름 우선
    for obj in scene.objects:
        if obj.type == "MESH" and any(kw in obj.name.lower() for kw in ("sphere", "ball")):
            return obj
    # 없으면 첫 번째 MESH
    for obj in scene.objects:
        if obj.type == "MESH":
            return obj
    return None


# ──────────────────────────────────────────────────
# 진입점
# ──────────────────────────────────────────────────
def main() -> None:
    args = _parse_args()

    albedo_img    = _load_image(args.albedo,    "sRGB")
    normal_img    = _load_image(args.normal,    "Non-Color")
    roughness_img = _load_image(args.roughness, "Non-Color")
    metallic_img  = _load_image(args.metallic,  "Non-Color")

    mat = _build_pbr_material(albedo_img, normal_img, roughness_img, metallic_img)

    scene  = bpy.context.scene
    sphere = _find_sphere(scene)
    if sphere is None:
        raise RuntimeError("[SD Library] Sphere 오브젝트를 씬에서 찾을 수 없습니다.")

    # 머티리얼 슬롯 교체 (없으면 추가)
    if sphere.data.materials:
        sphere.data.materials[0] = mat
    else:
        sphere.data.materials.append(mat)

    # 렌더 설정
    scene.render.resolution_x          = args.resolution
    scene.render.resolution_y          = args.resolution
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath               = args.output
    scene.view_settings.exposure        = args.exposure

    # 출력 디렉토리 생성
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)

    bpy.ops.render.render(write_still=True)
    print(f"[SD Library] 렌더 완료: {args.output}")


main()
