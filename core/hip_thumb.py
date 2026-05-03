"""
core/hip_thumb.py — Houdini GUI 모드로 HIP 뷰포트 썸네일 캡처 (Windows)

처리 흐름:
  1. HOUDINI_SCRIPT_POST_LOAD + HIP_THUMB_PID 환경변수 설정
  2. houdini.exe file.hip 실행
  3. Houdini 창 대기 → 최대화
  4. ESC ×10 (스플래시 닫기)
  5. 신호 파일 대기 (씬 로드 + Frame All 완료)
  6. 신호 = "FAIL" → False 반환 (썸네일 미생성)
  7. 스크린샷 A (Frame All 전 폴백)
  8. 뷰포트 중앙 클릭 → H 키 (Frame All)
  9. 1.5초 대기
 10. 스크린샷 B → B 가 blank 면 A 사용
 11. 저장 + Houdini 강제 종료
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageGrab, ImageStat

# ── 경로 상수 ─────────────────────────────────────────────────────────────────
_SCRIPT_PATH = Path(__file__).parent.parent / "Houdini" / "hip_thumb_script.py"

# ── Houdini 창 타이틀 키워드 ──────────────────────────────────────────────────
_HOUDINI_KEYWORDS = ("Houdini",)

# ── Houdini 기본 레이아웃 기준 3D Viewport 비율 ───────────────────────────────
# 좌측 Network/Params 패널: ~35%, 상단 헤더: ~5%, 하단 셸프: ~10%
_VP_LEFT   = 0.35
_VP_TOP    = 0.05
_VP_RIGHT  = 1.00
_VP_BOTTOM = 0.90

# ── Win32 상수 ────────────────────────────────────────────────────────────────
KEYEVENTF_KEYUP      = 0x0002
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP   = 0x0004
VK_ESCAPE   = 0x1B
VK_CONTROL  = 0x11
VK_B        = 0x42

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


def _find_houdini_window(pid: int) -> int | None:
    if sys.platform != "win32":
        return None
    found: list[int] = []

    def _cb(hwnd: int, _: int) -> bool:
        if not _user32.IsWindowVisible(hwnd):
            return True
        if _window_pid(hwnd) != pid:
            return True
        title = _window_title(hwnd)
        if title and any(k in title for k in _HOUDINI_KEYWORDS):
            found.append(hwnd)
        return True

    _user32.EnumWindows(_ENUMPROC(_cb), 0)
    return found[0] if found else None


def _wait_for_window(pid: int, timeout: float = 90.0) -> int | None:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        hwnd = _find_houdini_window(pid)
        if hwnd:
            return hwnd
        time.sleep(0.25)
    return None


def _wait_for_signal(signal_path: Path, timeout: float) -> bool:
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        if signal_path.exists():
            return True
        time.sleep(0.2)
    return False


# ── 키 입력 ───────────────────────────────────────────────────────────────────

def _send_esc(count: int) -> None:
    for _ in range(count):
        _user32.keybd_event(VK_ESCAPE, 0, 0, 0)
        time.sleep(0.03)
        _user32.keybd_event(VK_ESCAPE, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(0.04)


def _send_ctrl_b() -> None:
    """Ctrl+B — Houdini Maximize Pane (뷰포트 패널 최대화/복원 토글)."""
    _user32.keybd_event(VK_CONTROL, 0, 0, 0)
    time.sleep(0.03)
    _user32.keybd_event(VK_B, 0, 0, 0)
    time.sleep(0.03)
    _user32.keybd_event(VK_B, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.03)
    _user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)
    time.sleep(0.05)


# ── 마우스 ────────────────────────────────────────────────────────────────────

def _window_center(hwnd: int) -> tuple[int, int] | None:
    """Houdini 창의 중앙 좌표를 반환합니다."""
    rect = wt.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    l, t, r, b = rect.left, rect.top, rect.right, rect.bottom
    if r - l < 200 or b - t < 200:
        return None
    return ((l + r) // 2, (t + b) // 2)


def _mouse_move_click(x: int, y: int) -> None:
    _user32.SetCursorPos(x, y)
    time.sleep(0.05)
    _user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.03)
    _user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    time.sleep(0.05)


# ── 스크린샷 ──────────────────────────────────────────────────────────────────

def _is_blank(img: Image.Image, threshold: float = 235.0) -> bool:
    stat = ImageStat.Stat(img.convert("L"))
    return stat.mean[0] >= threshold


def _capture_pane(hwnd: int, resolution: int) -> Image.Image | None:
    """
    Ctrl+B 로 최대화된 Houdini 뷰포트 패널을 캡처합니다.
    메뉴바(상단 4%)·상태바(하단 4%)를 제외하고 중앙 정사각형을 크롭합니다.
    """
    rect = wt.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    l, t, r, b = rect.left, rect.top, rect.right, rect.bottom
    w, h = r - l, b - t
    if w < 200 or h < 200:
        return None

    shot = ImageGrab.grab(bbox=(l, t, r, b), all_screens=True)
    sw, sh = shot.width, shot.height

    # 상단 메뉴바·타이틀, 하단 상태바 제외
    vp = shot.crop((0, int(sh * 0.04), sw, int(sh * 0.96)))
    vw, vh = vp.width, vp.height
    side   = min(vw, vh)
    cx, cy = vw // 2, vh // 2
    half   = side // 2
    square = vp.crop((cx - half, cy - half, cx + half, cy + half))
    return square.resize((resolution, resolution), Image.LANCZOS)


# ── 프로세스 종료 ─────────────────────────────────────────────────────────────

def _kill_proc(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass


# ── 공개 API ──────────────────────────────────────────────────────────────────

def generate_thumbnail(
    hip_path:       Path,
    output_path:    Path,
    houdini_exe:    Path,
    resolution:     int   = 512,
    load_wait:      float = 60.0,
    window_timeout: float = 90.0,
) -> bool:
    """
    Houdini GUI 모드로 HIP 파일을 열어 뷰포트 썸네일을 output_path 에 저장합니다.

    순서: ESC ×10 → 씬 로드 대기 → 화면 중앙 클릭(3D 뷰 활성화)
          → Ctrl+B(패널 최대화) → 스크린샷 → Ctrl+B(패널 복원) → 강제 종료
    씬 로드 실패(FAIL 신호) 시 False 반환하여 썸네일을 생성하지 않습니다.
    """
    if sys.platform != "win32":
        return False
    if not houdini_exe.exists():
        return False
    if not hip_path.exists():
        return False
    if not _SCRIPT_PATH.exists():
        return False

    import tempfile
    tmp         = Path(tempfile.gettempdir())
    signal_path = tmp / f"hip_ready_{os.getpid()}.signal"

    env = os.environ.copy()
    env["HOUDINI_SCRIPT_POST_LOAD"] = str(_SCRIPT_PATH)
    env["HIP_THUMB_PID"]            = str(os.getpid())

    try:
        proc = subprocess.Popen(
            [str(houdini_exe), str(hip_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )
    except OSError:
        return False

    try:
        hwnd = _wait_for_window(proc.pid, timeout=window_timeout)
        if not hwnd:
            return False

        _user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)
        _send_esc(4)
        time.sleep(0.1)

        signal_seen = _wait_for_signal(
            signal_path,
            timeout=max(0.0, min(float(load_wait), float(window_timeout))),
        )
        if signal_seen and signal_path.exists():
            status = signal_path.read_text(encoding="utf-8").strip()
            if status == "FAIL":
                return False

        if signal_seen:
            time.sleep(load_wait)

        hwnd = _find_houdini_window(proc.pid) or hwnd
        _user32.SetForegroundWindow(hwnd)
        time.sleep(0.15)

        center = _window_center(hwnd)
        if center:
            _mouse_move_click(center[0], center[1])
            time.sleep(0.1)

        _send_ctrl_b()
        time.sleep(0.2)

        hwnd = _find_houdini_window(proc.pid) or hwnd
        img = _capture_pane(hwnd, resolution)
        if img is None:
            return False

        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_path))
        return output_path.exists()

        # ① Houdini 창 대기
        hwnd = _wait_for_window(proc.pid, timeout=window_timeout)
        if not hwnd:
            return False

        # ② 포그라운드 + ESC ×10 (스플래시 닫기)
        _user32.SetForegroundWindow(hwnd)
        time.sleep(0.5)
        _send_esc(10)
        time.sleep(0.3)

        # ③ 씬 로드 + Frame All 완료 대기
        _wait_for_signal(signal_path, timeout=window_timeout)

        # 씬 로드 실패 감지 → 썸네일 미생성
        if signal_path.exists():
            status = signal_path.read_text(encoding="utf-8").strip()
            if status == "FAIL":
                return False

        time.sleep(load_wait)

        hwnd = _find_houdini_window(proc.pid) or hwnd
        _user32.SetForegroundWindow(hwnd)
        time.sleep(0.5)

        # ④ 화면 중앙 클릭 → 3D 뷰 활성화
        center = _window_center(hwnd)
        if center:
            _mouse_move_click(center[0], center[1])
            time.sleep(0.3)

        # ⑤ Ctrl+B → 뷰포트 패널 최대화
        _send_ctrl_b()
        time.sleep(0.5)

        # ⑥ 스크린샷 (패널 최대화 상태)
        hwnd = _find_houdini_window(proc.pid) or hwnd
        img  = _capture_pane(hwnd, resolution)
        if img is None:
            return False

        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_path))

        # ⑦ Ctrl+B → 패널 복원
        _send_ctrl_b()
        time.sleep(0.3)

        return output_path.exists()

    except Exception:
        return False

    finally:
        signal_path.unlink(missing_ok=True)
        _kill_proc(proc)
