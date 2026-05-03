"""
Blender/fbx_render_script.py - fast FBX thumbnail renderer.

Runs inside Blender in background mode:
    blender --background --factory-startup --python fbx_render_script.py -- input.fbx output.png 512
"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from mathutils import Vector

import bpy


def _args() -> tuple[Path, Path, int]:
    argv = sys.argv
    if "--" not in argv:
        raise SystemExit("missing -- args")
    rest = argv[argv.index("--") + 1 :]
    if len(rest) < 2:
        raise SystemExit("usage: <fbx_path> <output_path> [resolution]")
    resolution = int(rest[2]) if len(rest) > 2 else 512
    return Path(rest[0]), Path(rest[1]), max(64, resolution)


def _clear_scene() -> None:
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()


def _import_fbx(path: Path) -> None:
    bpy.ops.import_scene.fbx(filepath=str(path))


def _bounds(objects: list[bpy.types.Object]) -> tuple[Vector, Vector] | None:
    corners: list[Vector] = []
    for obj in objects:
        if obj.type not in {"MESH", "CURVE", "SURFACE", "META", "FONT", "ARMATURE"}:
            continue
        corners.extend(obj.matrix_world @ Vector(corner) for corner in obj.bound_box)
    if not corners:
        return None
    min_v = Vector((min(v.x for v in corners), min(v.y for v in corners), min(v.z for v in corners)))
    max_v = Vector((max(v.x for v in corners), max(v.y for v in corners), max(v.z for v in corners)))
    return min_v, max_v


def _setup_camera(objects: list[bpy.types.Object]) -> None:
    bounds = _bounds(objects)
    if bounds is None:
        center = Vector((0.0, 0.0, 0.0))
        radius = 1.0
    else:
        min_v, max_v = bounds
        center = (min_v + max_v) * 0.5
        radius = max((max_v - min_v).length * 0.5, 0.5)

    cam_data = bpy.data.cameras.new("Thumbnail Camera")
    cam = bpy.data.objects.new("Thumbnail Camera", cam_data)
    bpy.context.collection.objects.link(cam)

    direction = Vector((0.85, -1.05, 0.65)).normalized()
    distance = radius / math.tan(math.radians(cam_data.angle) * 0.5) * 1.55
    cam.location = center + direction * distance
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam_data.lens = 55
    cam_data.dof.use_dof = False
    bpy.context.scene.camera = cam

    light_data = bpy.data.lights.new("Key Area", "AREA")
    light = bpy.data.objects.new("Key Area", light_data)
    bpy.context.collection.objects.link(light)
    light.location = center + Vector((-radius * 1.5, -radius * 2.0, radius * 3.0))
    light.rotation_euler = (center - light.location).to_track_quat("-Z", "Y").to_euler()
    light_data.energy = 450
    light_data.size = max(radius * 3.0, 2.0)


def _configure_render(output: Path, resolution: int) -> None:
    scene = bpy.context.scene
    scene.render.filepath = str(output)
    scene.render.resolution_x = resolution
    scene.render.resolution_y = resolution
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"

    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "BLENDER_WORKBENCH"):
        try:
            scene.render.engine = engine
            break
        except TypeError:
            continue

    world = scene.world or bpy.data.worlds.new("World")
    scene.world = world
    world.color = (0.78, 0.78, 0.78)

    if scene.render.engine == "BLENDER_WORKBENCH":
        scene.display.shading.light = "STUDIO"
        scene.display.shading.color_type = "MATERIAL"
        scene.display.shading.background_type = "VIEWPORT"
        scene.display.shading.background_color = (0.78, 0.78, 0.78)


def main() -> None:
    fbx_path, output_path, resolution = _args()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    _clear_scene()
    _import_fbx(fbx_path)
    _setup_camera(list(bpy.context.scene.objects))
    _configure_render(output_path, resolution)
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
