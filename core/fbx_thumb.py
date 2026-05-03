"""
core/fbx_thumb.py — Blender GUI 모드로 FBX 뷰포트 썸네일 캡처 (Windows)

처리 흐름:
  1. FBX 경로를 temp JSON 에 기록
  2. blender.exe --python fbx_thumb_script.py 실행 (GUI 모드)
  3. Blender 창 대기 → 최대화
  4. ESC ×10 (스플래시 화면 닫기)
  5. 신호 파일 대기 (FBX import 완료)
  6. 스크린샷 A (Frame All 전 — 폴백용)
  7. 뷰포트에 마우스 이동 → Home 키 (Frame All)
  8. 1.5초 대기
  9. 스크린샷 B (Frame All 후 — 실제 썸네일)
 10. Blender 강제 종료
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageGrab, ImageStat

# ── 경로 상수 ─────────────────────────────────────────────────────────────────
_SCRIPT_PATH = Path(__file__).parent.parent / "Blender" / "fbx_thumb_script.py"
_RENDER_SCRIPT_PATH = Path(__file__).parent.parent / "Blender" / "fbx_render_script.py"

# ── Blender 창 타이틀 키워드 ──────────────────────────────────────────────────
_BLENDER_KEYWORDS = ("Blender",)

# ── Blender General Workspace 기준 3D Viewport 비율 ───────────────────────────
# 상단 헤더: 4%, 우측 Properties: 29%, 하단 Timeline: 18%
_VP_LEFT   = 0.00
_VP_TOP    = 0.04
_VP_RIGHT  = 0.71
_VP_BOTTOM = 0.82

# ── Win32 상수 ────────────────────────────────────────────────────────────────
SW_MAXIMIZE          = 3
SW_RESTORE           = 9
KEYEVENTF_KEYUP      = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001
MOUSEEVENTF_LEFTDOWN  = 0x0002
MOUSEEVENTF_LEFTUP    = 0x0004
VK_ESCAPE = 0x1B
VK_HOME   = 0x24

if sys.platform == "win32":
    _user32   = ctypes.windll.user32
    _ENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)


# ── Win32 창 탐색 ─────────────────────────────────────────────────────────────

def _window_title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    _user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def _window_pid(hwnd: int) -> int:
    pid = wt.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _find_blender_window(pid: int) -> int | None:
    if sys.platform != "win32":
        return None
    found: list[int] = []

    def _cb(hwnd: int, _: int) -> bool:
        if not _user32.IsWindowVisible(hwnd):
            return True
        if _window_pid(hwnd) != pid:
            return True
        title = _window_title(hwnd)
        if title and any(k in title for k in _BLENDER_KEYWORDS):
            found.append(hwnd)
        return True

    _user32.EnumWindows(_ENUMPROC(_cb), 0)
    return found[0] if found else None


def _wait_for_window(pid: int, timeout: float = 90.0) -> int | None:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        hwnd = _find_blender_window(pid)
        if hwnd:
            return hwnd
        time.sleep(1.0)
    return None


def _wait_for_signal(signal_path: Path, timeout: float) -> bool:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        if signal_path.exists():
            return True
        time.sleep(0.5)
    return False


# ── 키 입력 ───────────────────────────────────────────────────────────────────

def _send_esc(count: int) -> None:
    """ESC 키를 count 회 전송합니다."""
    for _ in range(count):
        _user32.keybd_event(VK_ESCAPE, 0, 0, 0)
        time.sleep(0.05)
        _user32.keybd_event(VK_ESCAPE, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.08)


def _send_home() -> None:
    """Home 키 (Blender 3D Viewport = View All / Frame All) 를 전송합니다."""
    _user32.keybd_event(VK_HOME, 0, KEYEVENTF_EXTENDEDKEY, 0)
    time.sleep(0.05)
    _user32.keybd_event(VK_HOME, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)
    time.sleep(0.1)


# ── 마우스 ────────────────────────────────────────────────────────────────────

def _viewport_center(hwnd: int) -> tuple[int, int] | None:
    """Blender 창에서 3D Viewport 추정 중심 좌표(스크린)를 반환합니다."""
    rect = wt.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    l, t, r, b = rect.left, rect.top, rect.right, rect.bottom
    w, h = r - l, b - t
    if w < 200 or h < 200:
        return None
    cx = l + int(w * (_VP_LEFT + _VP_RIGHT) / 2)
    cy = t + int(h * (_VP_TOP + _VP_BOTTOM) / 2)
    return cx, cy


def _mouse_move_click(x: int, y: int) -> None:
    """지정 좌표로 마우스를 이동하고 왼쪽 클릭합니다."""
    _user32.SetCursorPos(x, y)
    time.sleep(0.15)
    _user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.05)
    _user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    time.sleep(0.1)


# ── 스크린샷 ──────────────────────────────────────────────────────────────────

def _is_blank(img: Image.Image, threshold: float = 235.0) -> bool:
    stat = ImageStat.Stat(img.convert("L"))
    return stat.mean[0] >= threshold


def _capture_viewport(hwnd: int, resolution: int) -> Image.Image | None:
    """Blender 창에서 3D Viewport 영역을 캡처 후 resolution×resolution 으로 반환합니다."""
    rect = wt.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    l, t, r, b = rect.left, rect.top, rect.right, rect.bottom
    w, h = r - l, b - t
    if w < 200 or h < 200:
        return None

    shot = ImageGrab.grab(bbox=(l, t, r, b), all_screens=True)
    sw, sh = shot.width, shot.height

    vp = shot.crop((
        int(sw * _VP_LEFT),
        int(sh * _VP_TOP),
        int(sw * _VP_RIGHT),
        int(sh * _VP_BOTTOM),
    ))
    vw, vh = vp.width, vp.height
    side   = min(vw, vh)
    cx, cy = vw // 2, vh // 2
    half   = side // 2
    square = vp.crop((cx - half, cy - half, cx + half, cy + half))
    return square.resize((resolution, resolution), Image.LANCZOS)


# ── 프로세스 종료 ─────────────────────────────────────────────────────────────

def _kill_proc(proc: subprocess.Popen) -> None:
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def _generate_thumbnail_headless(
    fbx_path: Path,
    output_path: Path,
    blender_exe: Path,
    resolution: int,
    timeout: float,
) -> bool:
    """Render the FBX thumbnail directly in Blender background mode."""
    if not blender_exe.exists() or not fbx_path.exists() or not _RENDER_SCRIPT_PATH.exists():
        return False

    tmp_output = output_path.with_name(f".{output_path.stem}.tmp{output_path.suffix}")
    tmp_output.unlink(missing_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        str(blender_exe),
        "--background",
        "--factory-startup",
        "--python",
        str(_RENDER_SCRIPT_PATH),
        "--",
        str(fbx_path),
        str(tmp_output),
        str(int(resolution)),
    ]

    try:
        result = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=max(10.0, float(timeout)),
            shell=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        tmp_output.unlink(missing_ok=True)
        return False

    if result.returncode != 0 or not tmp_output.exists():
        tmp_output.unlink(missing_ok=True)
        return False

    try:
        with Image.open(tmp_output) as img:
            img.load()
            if _is_blank(img):
                tmp_output.unlink(missing_ok=True)
                return False
    except Exception:
        tmp_output.unlink(missing_ok=True)
        return False

    tmp_output.replace(output_path)
    return output_path.exists()


# ── 공개 API ──────────────────────────────────────────────────────────────────

def generate_thumbnail(
    fbx_path:       Path,
    output_path:    Path,
    blender_exe:    Path,
    resolution:     int   = 512,
    load_wait:      float = 30.0,
    window_timeout: float = 90.0,
) -> bool:
    """
    Blender GUI 모드로 FBX 파일을 열어 뷰포트 썸네일을 output_path 에 저장합니다.

    순서: ESC ×10 → 스크린샷 A → Frame All(Home) → 스크린샷 B → 종료
    스크린샷 B 를 썸네일로 사용하며, B 가 blank 이면 A 로 폴백합니다.
    """
    if not blender_exe.exists():
        return False
    if not fbx_path.exists():
        return False

    if _generate_thumbnail_headless(
        fbx_path=fbx_path,
        output_path=output_path,
        blender_exe=blender_exe,
        resolution=resolution,
        timeout=window_timeout,
    ):
        return True

    if sys.platform != "win32":
        return False
    if not _SCRIPT_PATH.exists():
        return False

    # ── Blender 실행 ─────────────────────────────────────────────────────────
    try:
        proc = subprocess.Popen(
            [str(blender_exe), "--python", str(_SCRIPT_PATH)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return False

    pid         = proc.pid
    tmp         = Path(tempfile.gettempdir())
    info_path   = tmp / f"fbx_import_{pid}.json"
    signal_path = tmp / f"fbx_ready_{pid}.signal"

    # FBX 경로를 temp 파일에 기록 (스크립트가 타이머에서 읽음)
    info_path.write_text(
        json.dumps({"fbx_path": str(fbx_path)}, ensure_ascii=False),
        encoding="utf-8",
    )

    try:
        # ① Blender 창 대기
        hwnd = _wait_for_window(pid, timeout=window_timeout)
        if not hwnd:
            return False

        # ② 최대화 + 포그라운드
        _user32.ShowWindow(hwnd, SW_MAXIMIZE)
        _user32.SetForegroundWindow(hwnd)
        time.sleep(0.5)

        # ③ ESC ×10 — 스플래시 화면 및 잔여 다이얼로그 닫기
        _send_esc(10)
        time.sleep(0.3)

        # ④ FBX import 완료 대기 (fbx_thumb_script.py 신호)
        _wait_for_signal(signal_path, timeout=window_timeout)

        # import 실패(ASCII FBX 등) 감지 → 스크린샷 없이 종료
        if signal_path.exists():
            status = signal_path.read_text(encoding="utf-8").strip()
            if status == "FAIL":
                return False

        time.sleep(load_wait)

        hwnd = _find_blender_window(pid) or hwnd
        _user32.SetForegroundWindow(hwnd)
        time.sleep(0.5)

        # ⑤ 스크린샷 A — Frame All 전 (폴백용)
        shot_a = _capture_viewport(hwnd, resolution)

        # ⑥ 뷰포트 중앙에 마우스 이동 + 클릭 (포커스 확보)
        center = _viewport_center(hwnd)
        if center:
            _mouse_move_click(center[0], center[1])
            time.sleep(0.2)

        # ⑦ Home 키 → Frame All (View All)
        _send_home()
        time.sleep(1.5)

        # ⑧ 스크린샷 B — Frame All 후 (실제 썸네일)
        hwnd  = _find_blender_window(pid) or hwnd
        shot_b = _capture_viewport(hwnd, resolution)

        # ⑨ 최적 이미지 선택
        img = shot_b if (shot_b is not None and not _is_blank(shot_b)) else shot_a
        if img is None:
            return False

        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_path))
        return output_path.exists()

    except Exception:
        return False

    finally:
        info_path.unlink(missing_ok=True)
        signal_path.unlink(missing_ok=True)
        _kill_proc(proc)
