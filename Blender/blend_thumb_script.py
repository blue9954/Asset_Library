"""
Blender/blend_thumb_script.py — 썸네일 준비 스크립트 (Blender 내부 실행)

실행 방법:
    blender.exe <file.blend> --python blend_thumb_script.py

동작 순서 (파일 로드 후 1.5 초 지연 타이머):
    1. 씬 전체가 보이도록 3D Viewport Frame All 실행
    2. bpy.ops.render.opengl 로 512×512 PNG 렌더 → {tempdir}/blend_render_{pid}.png
       (렌더 실패 시 Win32 스크린샷 폴백으로 자동 전환됨)
    3. .blend 파일 저장 (뷰포트 상태 보존)
    4. 준비 완료 신호 파일 생성 → {tempdir}/blend_ready_{pid}.signal
"""
import os
import pathlib
import tempfile

import bpy

_PID       = os.getpid()
_TMP       = pathlib.Path(tempfile.gettempdir())
_SIGNAL    = _TMP / f"blend_ready_{_PID}.signal"
_RENDER    = _TMP / f"blend_render_{_PID}.png"
_THUMB_PX  = 512


def _find_view3d_ctx() -> dict | None:
    """첫 번째 3D Viewport의 컨텍스트 딕셔너리를 반환합니다."""
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            for region in area.regions:
                if region.type != "WINDOW":
                    continue
                return {
                    "window":     window,
                    "screen":     window.screen,
                    "area":       area,
                    "region":     region,
                    "space_data": area.spaces.active,
                }
    return None


def _frame_all(ctx: dict) -> None:
    with bpy.context.temp_override(**ctx):
        bpy.ops.view3d.view_all()


def _render_opengl(ctx: dict) -> bool:
    """
    3D Viewport를 512×512 PNG로 렌더합니다.
    성공 시 _RENDER 경로에 파일이 생성됩니다.
    """
    scene  = bpy.context.scene
    render = scene.render

    old = {
        "filepath":    render.filepath,
        "res_x":       render.resolution_x,
        "res_y":       render.resolution_y,
        "res_pct":     render.resolution_percentage,
        "file_format": render.image_settings.file_format,
        "color_mode":  render.image_settings.color_mode,
    }

    render.filepath                  = str(_RENDER)
    render.resolution_x              = _THUMB_PX
    render.resolution_y              = _THUMB_PX
    render.resolution_percentage     = 100
    render.image_settings.file_format = "PNG"
    render.image_settings.color_mode  = "RGB"

    ok = False
    try:
        with bpy.context.temp_override(**ctx):
            bpy.ops.render.opengl(write_still=True)
        ok = _RENDER.exists()
    except Exception:
        pass
    finally:
        render.filepath                  = old["filepath"]
        render.resolution_x              = old["res_x"]
        render.resolution_y              = old["res_y"]
        render.resolution_percentage     = old["res_pct"]
        render.image_settings.file_format = old["file_format"]
        render.image_settings.color_mode  = old["color_mode"]

    return ok


def _run() -> None:
    # 혹시 남은 이전 신호 파일 제거
    _SIGNAL.unlink(missing_ok=True)
    _RENDER.unlink(missing_ok=True)

    ctx = _find_view3d_ctx()
    if ctx:
        _frame_all(ctx)
        _render_opengl(ctx)   # 실패해도 신호 파일은 반드시 생성

    # .blend 파일 저장 (뷰포트 위치 보존)
    try:
        bpy.ops.wm.save_mainfile()
    except Exception:
        pass

    # 준비 완료 신호
    _SIGNAL.touch()


# 파일 로드 후 UI가 초기화될 때까지 1.5 초 대기 후 실행
bpy.app.timers.register(_run, first_interval=1.5)
