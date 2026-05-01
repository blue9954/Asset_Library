"""
core/blend_screenshot.py — Blender .blend 파일 뷰포트 썸네일 캡처 (Windows)

처리 흐름:
  blender.exe <blend_path> --python blend_thumb_script.py 실행
  → Blender 창 대기 (Win32 PID 기반)
  → blend_thumb_script.py 신호 파일 대기 (Frame All + Save 완료)
  ─ 경로 A: 스크립트가 PNG 렌더에 성공 → PNG 직접 사용 (UI 크롬 없음)
  ─ 경로 B: 렌더 실패 → Win32 스크린샷 + 뷰포트 영역 크롭
  → 썸네일 저장 후 Blender 강제 종료
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageGrab, ImageStat

# ── 경로 상수 ────────────────────────────────────────────────────────────────
_SCRIPT_PATH = Path(__file__).parent.parent / "Blender" / "blend_thumb_script.py"

# ── Blender 창 타이틀 키워드 ─────────────────────────────────────────────────
_BLENDER_KEYWORDS = ("Blender",)

# ── Blender 기본 General Workspace 기준 3D Viewport 비율 ─────────────────────
# 상단 헤더: 4%, 우측 Properties 패널: 29%, 하단 Timeline: 18%
# 나머지가 3D Viewport 영역.
_VP_LEFT   = 0.00
_VP_TOP    = 0.04
_VP_RIGHT  = 0.71
_VP_BOTTOM = 0.82

# ── Win32 상수 ───────────────────────────────────────────────────────────────
SW_MAXIMIZE = 3
SW_RESTORE  = 9

if sys.platform == "win32":
    _user32   = ctypes.windll.user32
    _ENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)


# ── Win32 창 탐색 ────────────────────────────────────────────────────────────

def _window_title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    _user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def _window_pid(hwnd: int) -> int:
    pid = wt.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _find_blender_window(pid: int) -> int | None:
    """지정 PID 의 Blender 메인 창 핸들을 반환합니다."""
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
    """Blender 창이 나타날 때까지 최대 timeout 초 대기합니다."""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        hwnd = _find_blender_window(pid)
        if hwnd:
            return hwnd
        time.sleep(1.0)
    return None


def _wait_for_signal(signal_path: Path, timeout: float) -> bool:
    """blend_thumb_script.py 가 생성하는 .signal 파일을 대기합니다."""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        if signal_path.exists():
            return True
        time.sleep(0.5)
    return False


# ── 뷰포트 리프레시 ──────────────────────────────────────────────────────────

def _refresh_viewport(hwnd: int, wait: float = 1.5) -> None:
    """창 복원→재최대화로 뷰포트 리렌더를 유도합니다."""
    try:
        _user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.3)
        _user32.ShowWindow(hwnd, SW_MAXIMIZE)
        _user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    time.sleep(wait)


# ── 스크린샷 ─────────────────────────────────────────────────────────────────

def _is_blank_image(img: Image.Image, threshold: float = 235.0) -> bool:
    """그레이스케일 평균 밝기 ≥ threshold 이면 블랭크(흰 화면)로 판단합니다."""
    stat = ImageStat.Stat(img.convert("L"))
    return stat.mean[0] >= threshold


def _capture_viewport(hwnd: int, resolution: int) -> Image.Image | None:
    """
    Blender 창에서 3D Viewport 추정 영역을 캡처하고 resolution×resolution 으로 반환합니다.

    Blender General Workspace 기준 비율로 뷰포트 영역을 추출한 뒤 중앙 정사각형 크롭.
    """
    rect = wt.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    l, t, r, b = rect.left, rect.top, rect.right, rect.bottom
    if r - l < 200 or b - t < 200:
        return None

    shot = ImageGrab.grab(bbox=(l, t, r, b), all_screens=True)
    w, h = shot.width, shot.height

    vp = shot.crop((
        int(w * _VP_LEFT),
        int(h * _VP_TOP),
        int(w * _VP_RIGHT),
        int(h * _VP_BOTTOM),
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


# ── 공개 API ─────────────────────────────────────────────────────────────────

def capture_blend_thumbnail(
    blend_path:     Path,
    output_path:    Path,
    blender_exe:    Path,
    resolution:     int   = 512,
    load_wait:      float = 20.0,
    window_timeout: float = 90.0,
) -> bool:
    """
    Blender에서 .blend 파일을 열어 뷰포트 썸네일을 output_path 에 저장합니다.

    Parameters
    ----------
    blend_path : Path
        처리할 .blend 파일
    output_path : Path
        썸네일 PNG 저장 경로
    blender_exe : Path
        blender.exe 실행 파일 경로
    resolution : int
        출력 이미지 크기 (정사각형 픽셀)
    load_wait : float
        신호 파일 대기 시간(초) — Frame All + OpenGL 렌더 완료까지
    window_timeout : float
        Blender 창 출현 대기 최대 시간(초)

    Returns
    -------
    bool
        썸네일 저장 성공 시 True
    """
    if sys.platform != "win32":
        return False
    if not blender_exe.exists():
        return False
    if not blend_path.exists():
        return False
    if not _SCRIPT_PATH.exists():
        return False

    try:
        proc = subprocess.Popen(
            [str(blender_exe), str(blend_path), "--python", str(_SCRIPT_PATH)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return False

    pid          = proc.pid
    tmp          = Path(tempfile.gettempdir())
    signal_path  = tmp / f"blend_ready_{pid}.signal"
    render_path  = tmp / f"blend_render_{pid}.png"

    try:
        # ① Blender 창 대기
        hwnd = _wait_for_window(pid, timeout=window_timeout)
        if not hwnd:
            return False

        # ② 최대화
        _user32.ShowWindow(hwnd, SW_MAXIMIZE)

        # ③ 신호 파일 대기 (Frame All + 렌더 + Save 완료)
        _wait_for_signal(signal_path, timeout=load_wait)

        # ─── 경로 A: OpenGL 렌더 PNG 사용 ──────────────────────────────────
        if render_path.exists():
            try:
                img = Image.open(render_path).convert("RGB")
                if not _is_blank_image(img):
                    img_out = img.resize((resolution, resolution), Image.LANCZOS)
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    img_out.save(str(output_path))
                    return output_path.exists()
            except Exception:
                pass  # 렌더 PNG 손상 시 Win32 폴백으로 진행

        # ─── 경로 B: Win32 스크린샷 폴백 ──────────────────────────────────
        hwnd = _find_blender_window(pid) or hwnd
        _refresh_viewport(hwnd, wait=1.0)

        img = _capture_viewport(hwnd, resolution)
        if img is None:
            return False

        # 블랭크 감지 시 1회 재시도
        if _is_blank_image(img):
            time.sleep(2.0)
            hwnd = _find_blender_window(pid) or hwnd
            _refresh_viewport(hwnd, wait=1.0)
            retry = _capture_viewport(hwnd, resolution)
            if retry is not None:
                img = retry

        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_path))
        return output_path.exists()

    except Exception:
        return False

    finally:
        signal_path.unlink(missing_ok=True)
        render_path.unlink(missing_ok=True)
        _kill_proc(proc)
