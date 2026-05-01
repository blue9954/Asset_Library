"""
Blender/fbx_thumb_script.py — FBX import 전용 스크립트 (Blender 내부 실행)

실행 방법:
    blender.exe --python fbx_thumb_script.py

동작 순서 (UI 초기화 후 2.0초 지연 타이머):
    1. {tempdir}/fbx_import_{pid}.json 에서 FBX 경로 읽기
    2. 기본 씬 오브젝트 삭제
    3. FBX 파일 import
    4. 준비 완료 신호 파일 → {tempdir}/fbx_ready_{pid}.signal

Frame All / 스크린샷은 host(fbx_thumb.py)에서 Win32 키 입력으로 처리합니다.
"""
import json
import os
import pathlib
import tempfile

import bpy

_PID    = os.getpid()
_TMP    = pathlib.Path(tempfile.gettempdir())
_INFO   = _TMP / f"fbx_import_{_PID}.json"
_SIGNAL = _TMP / f"fbx_ready_{_PID}.signal"


def _run() -> None:
    _SIGNAL.unlink(missing_ok=True)

    # temp 파일에서 FBX 경로 읽기
    if not _INFO.exists():
        _SIGNAL.touch()
        return

    try:
        data     = json.loads(_INFO.read_text(encoding="utf-8"))
        fbx_path = data["fbx_path"]
    except Exception:
        _SIGNAL.touch()
        return

    # 기본 씬 정리 (카메라·라이트·큐브)
    try:
        bpy.ops.object.select_all(action="SELECT")
        bpy.ops.object.delete()
    except Exception:
        pass

    # FBX import
    try:
        bpy.ops.import_scene.fbx(filepath=fbx_path)
    except Exception:
        # ASCII FBX 등 import 불가 → FAIL 신호로 host 에 알림
        _SIGNAL.write_text("FAIL", encoding="utf-8")
        return

    # import 성공 신호
    _SIGNAL.write_text("OK", encoding="utf-8")


# UI 초기화 후 2.0초 대기
bpy.app.timers.register(_run, first_interval=2.0)
