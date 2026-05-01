"""
Houdini/hip_thumb_script.py — HIP 씬 로드 후 Frame All + 신호 생성 스크립트

실행 방법 (환경변수로 Houdini 시작 시 자동 실행):
    HOUDINI_SCRIPT_POST_LOAD = /path/to/hip_thumb_script.py
    HIP_THUMB_PID            = {host PID}

동작 순서 (씬 로드 완료 후):
    1. 환경변수에서 host PID 읽기
    2. SceneViewer 찾아 frameAll() 실행
    3. 성공 → "OK" / 실패 → "FAIL" 신호 파일 기록
"""
import os
import pathlib
import tempfile

_PID    = int(os.environ.get("HIP_THUMB_PID", "0"))
_TMP    = pathlib.Path(tempfile.gettempdir())
_SIGNAL = _TMP / f"hip_ready_{_PID}.signal"


def _run() -> None:
    if _PID == 0:
        return

    _SIGNAL.unlink(missing_ok=True)

    try:
        import hou  # noqa: PLC0415

        desktop = hou.ui.curDesktop()
        viewer  = desktop.paneTabOfType(hou.paneTabType.SceneViewer)
        if viewer is not None:
            viewer.curViewport().frameAll()

        _SIGNAL.write_text("OK", encoding="utf-8")

    except Exception:
        _SIGNAL.write_text("FAIL", encoding="utf-8")


_run()
