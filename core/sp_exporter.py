"""
core/sp_exporter.py — Substance Painter 뷰포트 썸네일 생성

두 가지 방식을 지원합니다:
  1. 헤드리스 (SP 9.1+): --headless --python-script
  2. 플러그인 (SP 모든 버전): SP 사용자 플러그인 폴더에 임시 플러그인 설치 후 SP 정상 실행
     - Qt 타이머로 버전 업그레이드 등 팝업 다이얼로그 자동 수락 (300ms 주기)
     - ProjectOpened 이벤트 + 캡처 대기 후 export_viewport_image 호출
     - 이벤트 기반 순차 처리 (open → 대기 → capture → close → 다음 파일)
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

# ── 헤드리스 스크립트 템플릿 (SP 9.1+) ──────────────────────────────────────
_HEADLESS_SCRIPT_TEMPLATE = r'''
import json
import os

_TASK_FILE    = r"{task_file}"
_RESULTS_FILE = r"{results_file}"


def _write_results(results):
    try:
        with open(_RESULTS_FILE, "w", encoding="utf-8") as _f:
            json.dump(results, _f, ensure_ascii=False)
    except Exception:
        pass


def _run():
    import substance_painter.application as sp_app
    import substance_painter.export      as sp_export
    import substance_painter.project     as sp_proj

    if not os.path.exists(_TASK_FILE):
        sp_app.quit()
        return

    with open(_TASK_FILE, "r", encoding="utf-8") as f:
        task = json.load(f)

    size    = int(task.get("size", 512))
    results = []

    for item in task.get("files", []):
        spp_path = item["spp_path"]
        out_path = item["out_path"]
        try:
            sp_proj.open(spp_path)
            sp_export.export_viewport_image(out_path, size, size)
            sp_proj.close(sp_proj.ProjectSaveMode.DoNotSave)
            results.append({{"spp_path": spp_path, "success": True, "out_path": out_path}})
        except Exception as exc:
            results.append({{"spp_path": spp_path, "success": False, "error": str(exc)}})
        _write_results(results)

    sp_app.quit()


_run()
'''

# ── 플러그인 스크립트 템플릿 (SP 모든 버전) ──────────────────────────────────
# 설계 원칙:
#   - SUBSTANCE_PAINTER_PLUGINS_PATH 환경변수로 temp 폴더를 사용 → Documents 경로 무관
#   - 로딩 진단: 플러그인이 로드되면 _LOADED_FILE 생성 (로딩 여부 확인용)
#   - 다이얼로그 자동 수락: Qt 타이머 300ms 주기로 모든 QDialog 를 OK 처리
#     (구버전 업그레이드 다이얼로그 포함)
#   - 이벤트 기반 처리: ProjectOpened 이벤트 수신 후 {capture_delay_ms}ms 대기
#     (뷰포트 렌더링 완료 대기) → export_viewport_image 호출
#   - 순차 처리: open → 대기 → capture → close → 다음 파일 → ... → sp_app.quit()
#   - 에러 안전: 어떤 예외가 발생해도 반드시 sp_app.quit() 호출
_PLUGIN_SCRIPT_TEMPLATE = r'''
import json
import os

_TASK_FILE        = r"{task_file}"
_RESULTS_FILE     = r"{results_file}"
_PLUGIN_FILE      = r"{plugin_file}"
_LOADED_FILE      = r"{loaded_file}"
_CAPTURE_DELAY_MS = {capture_delay_ms}

# 플러그인 전역 상태
_g = {{
    "tasks":           [],
    "results":         [],
    "size":            512,
    "idx":             0,
    "dismiss_timer":   None,
    "capture_pending": False,
    "started":         False,
}}

# 팝업 자동 수락 버튼 텍스트 목록 (소문자)
_OK_TEXTS = {{"ok", "확인", "accept", "yes", "예", "continue", "계속", "update", "업데이트"}}


def _write_results():
    try:
        with open(_RESULTS_FILE, "w", encoding="utf-8") as _f:
            json.dump(_g["results"], _f, ensure_ascii=False)
    except Exception:
        pass


def _safe_quit():
    """에러 여부와 무관하게 SP를 종료합니다."""
    try:
        import substance_painter.application as _sp_app
        _write_results()
        if _g["dismiss_timer"] is not None:
            _g["dismiss_timer"].stop()
            _g["dismiss_timer"] = None
        for _f in (_PLUGIN_FILE, _LOADED_FILE):
            try:
                os.remove(_f)
            except Exception:
                pass
        _sp_app.quit()
    except Exception:
        pass


def _do_capture(spp_path, out_path):
    """뷰포트 이미지를 캡처하고 다음 파일로 이동합니다."""
    try:
        import substance_painter.export  as _sp_export
        import substance_painter.project as _sp_proj

        _g["capture_pending"] = False

        try:
            _sp_export.export_viewport_image(out_path, _g["size"], _g["size"])
            _g["results"].append({{"spp_path": spp_path, "success": True, "out_path": out_path}})
        except Exception as _exc:
            _g["results"].append({{"spp_path": spp_path, "success": False, "error": str(_exc)}})

        _write_results()

        try:
            _sp_proj.close(_sp_proj.ProjectSaveMode.DoNotSave)
        except Exception:
            pass

        _process_next()
    except Exception as _exc:
        _g["results"].append({{"spp_path": spp_path, "success": False, "error": "do_capture: " + str(_exc)}})
        _safe_quit()


def _on_project_opened(event):
    """ProjectOpened 이벤트 → 렌더링 대기 후 캡처 스케줄."""
    try:
        if _g["capture_pending"]:
            return
        _g["capture_pending"] = True

        item     = _g["tasks"][_g["idx"] - 1]
        spp_path = item["spp_path"]
        out_path = item["out_path"]

        try:
            from PySide6.QtCore import QTimer
        except ImportError:
            from PySide2.QtCore import QTimer

        QTimer.singleShot(_CAPTURE_DELAY_MS, lambda: _do_capture(spp_path, out_path))
    except Exception as _exc:
        _g["results"].append({{"spp_path": "unknown", "success": False, "error": "on_project_opened: " + str(_exc)}})
        _safe_quit()


def _process_next():
    """다음 SPP 파일 열기 — 모두 처리했으면 종료."""
    try:
        import substance_painter.project as _sp_proj

        if _g["idx"] >= len(_g["tasks"]):
            _safe_quit()
            return

        item = _g["tasks"][_g["idx"]]
        _g["idx"] += 1

        try:
            _sp_proj.open(item["spp_path"])
        except Exception as _exc:
            _g["results"].append({{
                "spp_path": item["spp_path"],
                "success":  False,
                "error":    str(_exc),
            }})
            _write_results()
            _g["capture_pending"] = False
            _process_next()
    except Exception as _exc:
        _g["results"].append({{"spp_path": "unknown", "success": False, "error": "process_next: " + str(_exc)}})
        _safe_quit()


def start_plugin():
    try:
        # 플러그인 로딩 확인용 마커 파일 생성
        try:
            open(_LOADED_FILE, "w").close()
        except Exception:
            pass

        import substance_painter.event as _sp_event

        # 태스크 파일이 없으면 즉시 종료
        if not os.path.exists(_TASK_FILE):
            import substance_painter.application as _sp_app
            _sp_app.quit()
            return

        with open(_TASK_FILE, "r", encoding="utf-8") as _f:
            _task = json.load(_f)

        _g["tasks"] = _task.get("files", [])
        _g["size"]  = int(_task.get("size", 512))

        # ── 팝업 다이얼로그 자동 수락 타이머 ────────────────────────────────
        try:
            from PySide6.QtCore import QTimer
            from PySide6.QtWidgets import QApplication, QDialog, QPushButton
        except ImportError:
            from PySide2.QtCore import QTimer
            from PySide2.QtWidgets import QApplication, QDialog, QPushButton

        def _dismiss_dialogs():
            _app = QApplication.instance()
            if _app is None:
                return
            for _w in _app.topLevelWidgets():
                if not (isinstance(_w, QDialog) and _w.isVisible()):
                    continue
                # 기본 버튼(isDefault) 우선, 없으면 OK 계열 텍스트
                _clicked = False
                for _btn in _w.findChildren(QPushButton):
                    if _btn.isDefault():
                        _btn.click()
                        _clicked = True
                        break
                if not _clicked:
                    for _btn in _w.findChildren(QPushButton):
                        if _btn.text().strip().lower() in _OK_TEXTS:
                            _btn.click()
                            break

        _g["dismiss_timer"] = QTimer()
        _g["dismiss_timer"].timeout.connect(_dismiss_dialogs)
        _g["dismiss_timer"].start(300)

        _sp_event.DISPATCHER.connect(_sp_event.ProjectOpened,      _on_project_opened)
        _sp_event.DISPATCHER.connect(_sp_event.ApplicationStarted, lambda _e: _process_next())

    except Exception as _exc:
        try:
            open(_RESULTS_FILE, "w").write(json.dumps([
                {{"spp_path": "plugin", "success": False, "error": "start_plugin: " + str(_exc)}}
            ]))
        except Exception:
            pass
        _safe_quit()


def close_plugin():
    if _g["dismiss_timer"] is not None:
        _g["dismiss_timer"].stop()
        _g["dismiss_timer"] = None
'''


# ── 유틸리티 ─────────────────────────────────────────────────────────────────

import os as _os  # subprocess env 조작용


def sp_supports_headless(sp_app_path: Path) -> bool:
    """
    SP 실행 파일 바이너리에 '--headless' 문자열이 포함되어 있으면 True.
    SP를 실행하지 않으므로 GUI 다이얼로그가 나타나지 않습니다.
    """
    needle     = b"--headless"
    chunk_size = 1024 * 1024
    overlap    = len(needle) - 1
    try:
        with sp_app_path.open("rb") as f:
            prev_tail = b""
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                if needle in (prev_tail + chunk):
                    return True
                prev_tail = chunk[-overlap:]
    except OSError:
        pass
    return False


def _write_task(tasks: list[dict], resolution: int) -> tuple[Path, Path]:
    """task JSON과 results 파일 경로를 반환합니다."""
    tmp          = Path(tempfile.gettempdir())
    task_file    = tmp / "sd_sp_thumb_task.json"
    results_file = tmp / "sd_sp_thumb_results.json"

    task_file.write_text(
        json.dumps({"size": resolution, "files": tasks}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if results_file.exists():
        results_file.unlink()

    return task_file, results_file


def _read_results(results_file: Path) -> dict[str, Path]:
    """results JSON을 파싱해 {spp_path: out_path} 매핑을 반환합니다."""
    if not results_file.exists():
        return {}
    try:
        raw: list[dict] = json.loads(results_file.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {
        item["spp_path"]: Path(item["out_path"])
        for item in raw
        if item.get("success") and Path(item.get("out_path", "")).exists()
    }


# ── 방식 1: 헤드리스 (SP 9.1+) ───────────────────────────────────────────────

def export_thumbnails_via_sp_headless(
    sp_app_path: Path,
    tasks: list[dict],
    resolution: int = 512,
    timeout: int = 600,
) -> dict[str, Path]:
    """SP --headless --python-script 방식으로 뷰포트 썸네일을 생성합니다."""
    if not tasks or not sp_app_path.exists():
        return {}

    task_file, results_file = _write_task(tasks, resolution)

    script_file = Path(tempfile.gettempdir()) / "sd_sp_headless_helper.py"
    script = _HEADLESS_SCRIPT_TEMPLATE.format(
        task_file    = str(task_file).replace("\\", "\\\\"),
        results_file = str(results_file).replace("\\", "\\\\"),
    )
    script_file.write_text(script, encoding="utf-8")

    try:
        subprocess.run(
            [str(sp_app_path), "--headless", "--python-script", str(script_file)],
            timeout=timeout,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (subprocess.TimeoutExpired, OSError):
        pass

    return _read_results(results_file)


# ── 방식 2: 플러그인 (SP 모든 버전) ──────────────────────────────────────────

def export_thumbnails_via_sp_plugin(
    sp_app_path: Path,
    tasks: list[dict],
    resolution: int = 512,
    timeout: int = 600,
    capture_delay_ms: int = 15000,
) -> dict[str, Path]:
    """
    SUBSTANCE_PAINTER_PLUGINS_PATH 환경변수로 임시 플러그인 폴더를 지정하고
    SP를 실행하여 뷰포트 썸네일을 생성합니다.

    Documents 폴더 경로(한국어 Windows 등)에 의존하지 않습니다.

    Parameters
    ----------
    capture_delay_ms : int
        ProjectOpened 이벤트 후 캡처까지 대기 시간 (ms).
        기본 15초 — 복잡한 프로젝트의 뷰포트 렌더링 완료를 기다립니다.
    """
    if not tasks or not sp_app_path.exists():
        return {}

    tmp          = Path(tempfile.gettempdir())
    task_file, results_file = _write_task(tasks, resolution)

    plugin_dir   = tmp / "sd_sp_plugins"
    loaded_file  = tmp / "sd_sp_plugin_loaded.flag"
    plugin_file  = plugin_dir / "sd_library_thumb_generator.py"

    plugin_dir.mkdir(parents=True, exist_ok=True)
    if loaded_file.exists():
        loaded_file.unlink()

    script = _PLUGIN_SCRIPT_TEMPLATE.format(
        task_file        = str(task_file).replace("\\", "\\\\"),
        results_file     = str(results_file).replace("\\", "\\\\"),
        plugin_file      = str(plugin_file).replace("\\", "\\\\"),
        loaded_file      = str(loaded_file).replace("\\", "\\\\"),
        capture_delay_ms = capture_delay_ms,
    )
    plugin_file.write_text(script, encoding="utf-8")

    # SUBSTANCE_PAINTER_PLUGINS_PATH 로 플러그인 디렉터리 지정
    env = _os.environ.copy()
    existing = env.get("SUBSTANCE_PAINTER_PLUGINS_PATH", "")
    env["SUBSTANCE_PAINTER_PLUGINS_PATH"] = (
        str(plugin_dir) + (";" + existing if existing else "")
    )

    try:
        subprocess.run(
            [str(sp_app_path), "--disable-modal-popup"],
            timeout=timeout,
            check=False,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (subprocess.TimeoutExpired, OSError):
        pass
    finally:
        for f in (plugin_file, loaded_file):
            if f.exists():
                f.unlink(missing_ok=True)

    return _read_results(results_file)
