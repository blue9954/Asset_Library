"""
core/sp_screenshot.py — SP 창 자동화 저장 방식 (Windows)

스크린샷 캡처 없이, SP에서 파일을 열고 Ctrl+S 로 저장한 뒤 닫습니다.
SP 저장 시 뷰포트 스크린샷이 ZIP 내 thumbnail.png 로 자동 삽입되며,
이후 Phase 1 (extract_embedded_thumbnail) 이 해당 이미지를 추출합니다.

처리 흐름 (파일 1개):
  SP 실행 (sp.exe --disable-modal-popup project.spp)
  → SP 창 대기 (최대 120초)
  → 팝업(버전 업그레이드 등) 자동 수락 + 파일명이 창 제목에 등장할 때까지 대기
  → 뷰포트 렌더링 대기 (팝업 처리 지속)
  → Ctrl+S 저장 → 저장 관련 팝업 처리
  → Alt+F4 종료 → 닫기 팝업 처리
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageGrab

# ── Windows API 상수 ──────────────────────────────────────────────────────────
VK_RETURN       = 0x0D
VK_CONTROL      = 0x11
VK_MENU         = 0x12    # Alt
VK_F            = 0x46    # 'F' — SP Frame All
VK_S            = 0x53
VK_F4           = 0x73
KEYEVENTF_KEYUP = 0x0002

GW_OWNER         = 4
GWL_STYLE        = -16
BS_DEFPUSHBUTTON = 0x0001
BM_CLICK         = 0x00F5
SW_MAXIMIZE      = 3
WM_KEYDOWN       = 0x0100
WM_KEYUP         = 0x0101

_OK_TEXTS    = frozenset({"ok", "확인", "yes", "예", "continue", "계속",
                           "update", "업데이트", "accept", "next", "다음",
                           "save", "저장"})
_SP_KEYWORDS = ("Substance 3D Painter", "Substance Painter")

if sys.platform == "win32":
    _user32   = ctypes.windll.user32
    _ENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    _ENUMCHLD = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


# ── 창 탐색 ───────────────────────────────────────────────────────────────────

def _window_title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    _user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def _window_pid(hwnd: int) -> int:
    pid = wt.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _find_sp_window(sp_pid: int = 0) -> int | None:
    """SP 창 핸들(HWND)을 반환합니다."""
    if sys.platform != "win32":
        return None
    found: list[int] = []

    def _cb(hwnd: int, _: int) -> bool:
        if not _user32.IsWindowVisible(hwnd):
            return True
        if sp_pid and _window_pid(hwnd) != sp_pid:
            return True
        if any(k in _window_title(hwnd) for k in _SP_KEYWORDS):
            found.append(hwnd)
        return True

    _user32.EnumWindows(_ENUMPROC(_cb), 0)
    return found[0] if found else None


def _wait_for_window(sp_pid: int = 0, timeout: float = 120) -> int | None:
    """SP 창이 나타날 때까지 대기합니다."""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        hwnd = _find_sp_window(sp_pid)
        if hwnd:
            return hwnd
        time.sleep(1)
    return None


# ── 팝업 처리 ────────────────────────────────────────────────────────────────

def _dismiss_once(hwnd_sp: int) -> bool:
    """
    SP 프로세스의 팝업을 한 번 탐색해 OK 버튼에 BM_CLICK 을 전송합니다.

    소유된 팝업(owned popup)뿐만 아니라 오너 없는 최상위 다이얼로그
    (버전 업그레이드 확인 창 등)도 처리합니다.
    Returns True if any popup was found.
    """
    sp_pid  = _window_pid(hwnd_sp)
    popups: list[int] = []

    def _top(hwnd: int, _: int) -> bool:
        if not _user32.IsWindowVisible(hwnd) or hwnd == hwnd_sp:
            return True
        if _window_pid(hwnd) != sp_pid:
            return True
        # GW_OWNER 제한 제거: 오너 없는 최상위 다이얼로그(버전 업그레이드 등)도 포함
        popups.append(hwnd)
        return True

    _user32.EnumWindows(_ENUMPROC(_top), 0)
    if not popups:
        return False

    for phwnd in popups:
        handled = [False]

        def _child(hwnd: int, _: int) -> bool:
            if not _user32.IsWindowVisible(hwnd):
                return True
            buf = ctypes.create_unicode_buffer(64)
            _user32.GetWindowTextW(hwnd, buf, 64)
            if buf.value.strip().lower() in _OK_TEXTS:
                _user32.SendMessageW(hwnd, BM_CLICK, 0, 0)
                handled[0] = True
                return False
            cls = ctypes.create_unicode_buffer(64)
            _user32.GetClassNameW(hwnd, cls, 64)
            if cls.value == "Button":
                style = _user32.GetWindowLongW(hwnd, GWL_STYLE)
                if style & BS_DEFPUSHBUTTON:
                    _user32.SendMessageW(hwnd, BM_CLICK, 0, 0)
                    handled[0] = True
                    return False
            return True

        _user32.EnumChildWindows(phwnd, _ENUMCHLD(_child), 0)
        if not handled[0]:
            _user32.PostMessageW(phwnd, WM_KEYDOWN, VK_RETURN, 0)
            _user32.PostMessageW(phwnd, WM_KEYUP,   VK_RETURN, 0)

    return True


def _wait_with_dismiss(hwnd_sp: int, seconds: float,
                       keyword: str = "",
                       check_interval: float = 1.0) -> bool:
    """
    지정 시간 동안 매 check_interval 초마다 팝업을 처리합니다.
    keyword 가 있으면 창 제목에 해당 문자열이 나타나면 즉시 True 반환.
    keyword 가 없으면 지정 시간 후 True 반환.
    """
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < seconds:
        if keyword and keyword.lower() in _window_title(hwnd_sp).lower():
            return True
        _dismiss_once(hwnd_sp)
        time.sleep(check_interval)
    return not keyword


# ── 키보드 자동화 ─────────────────────────────────────────────────────────────

def _key(vk: int, up: bool = False) -> None:
    _user32.keybd_event(vk, 0, KEYEVENTF_KEYUP if up else 0, 0)


def _ctrl_s(hwnd: int) -> None:
    _user32.SetForegroundWindow(hwnd)
    time.sleep(0.3)
    _key(VK_CONTROL)
    _key(VK_S)
    _key(VK_S, True)
    _key(VK_CONTROL, True)


def _alt_f4(hwnd: int) -> None:
    _user32.SetForegroundWindow(hwnd)
    time.sleep(0.3)
    _key(VK_MENU)
    _key(VK_F4)
    _key(VK_F4, True)
    _key(VK_MENU, True)


def _capture_center_square(hwnd: int, resolution: int) -> Image.Image | None:
    """
    전체 화면을 캡처한 뒤 화면 중심 기준 80% 영역을 정사각형으로 크롭합니다.
    HWND 기반 캡처 대신 전체 화면 캡처를 사용하여 안정성을 높입니다.
    """
    rect = wt.RECT()
    try:
        _user32.GetWindowRect(hwnd, ctypes.byref(rect))
        got_rect = True
    except Exception:
        got_rect = False

    bbox = None
    if got_rect:
        win_w = rect.right - rect.left
        win_h = rect.bottom - rect.top
        if win_w < 200 or win_h < 200:
            return None
        bbox = (rect.left, rect.top, rect.right, rect.bottom)

    shot = ImageGrab.grab(bbox=bbox)
    w, h = shot.width, shot.height
    if w < 200 or h < 200:
        return None

    # 화면 중심 기준 80% 트리밍
    trim_w = int(w * 0.80)
    trim_h = int(h * 0.80)
    cx, cy = w // 2, h // 2
    region = shot.crop((
        cx - trim_w // 2,
        cy - trim_h // 2,
        cx + trim_w // 2,
        cy + trim_h // 2,
    ))

    # 짧은 쪽 기준 정사각형 크롭
    rw, rh = region.size
    side = min(rw, rh)
    half = side // 2
    rcx, rcy = rw // 2, rh // 2
    square = region.crop((rcx - half, rcy - half, rcx + half, rcy + half))
    return square.resize((resolution, resolution), Image.LANCZOS)


def _kill_proc(proc: subprocess.Popen, graceful_timeout: float = 15) -> None:
    if graceful_timeout <= 0:
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        return

    try:
        proc.wait(timeout=graceful_timeout)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


# ── 공개 API ─────────────────────────────────────────────────────────────────

def _enter_loop(hwnd: int, duration: float = 10, interval: float = 0.5) -> None:
    """
    hwnd 창을 포그라운드로 가져오면서 duration 초 동안 Enter 키를 반복 전송합니다.

    버전 업그레이드 다이얼로그처럼 단일 OK 버튼 팝업을 처리하는 데 사용합니다.
    SetForegroundWindow 로 SP 계열 창에 포커스를 확보한 뒤 keybd_event 를 전송하므로
    BM_CLICK 방식과 달리 창 핸들·소유자 구조에 의존하지 않습니다.
    """
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < duration:
        try:
            _user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
        _user32.keybd_event(VK_RETURN, 0, 0, 0)
        time.sleep(0.05)
        _user32.keybd_event(VK_RETURN, 0, KEYEVENTF_KEYUP, 0)
        time.sleep(max(0, interval - 0.05))
        # 창이 전환되었을 수 있으므로 갱신
        updated = _find_sp_window()
        if updated:
            hwnd = updated


def open_and_save_spp(
    sp_app_path: Path,
    spp_path: Path,
    out_path: Path | None = None,
    resolution: int = 512,
    window_timeout: float = 120,
    load_wait: float = 60,
    dialog_dismiss_secs: float = 10,
    save_project: bool = True,
    project_title_timeout: float = 120,
) -> bool:
    """
    SP에서 SPP 파일을 열고, 렌더링 대기 후 스크린샷을 찍고 Ctrl+S 로 저장한 뒤 닫습니다.

    Parameters
    ----------
    sp_app_path : Path
        SP 실행 파일 경로
    spp_path : Path
        열 SPP 파일 경로
    out_path : Path | None
        스크린샷을 저장할 PNG 경로. None 이면 스크린샷을 생략합니다.
    resolution : int
        스크린샷 출력 크기 (정사각형 픽셀)
    window_timeout : float
        SP 창이 나타날 때까지 최대 대기 시간(초)
    load_wait : float
        파일명이 창 제목에 나타난 후 추가 렌더링 대기 시간(초)
    dialog_dismiss_secs : float
        SP 시작 직후 Enter 를 반복 전송하는 시간(초)

    Returns
    -------
    bool
        처리(저장·스크린샷 중 하나 이상)가 완료된 경우 True
    """
    if sys.platform != "win32":
        return False
    if not sp_app_path.exists():
        return False

    try:
        proc = subprocess.Popen(
            [str(sp_app_path), "--disable-modal-popup", str(spp_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return False

    sp_pid = proc.pid

    try:
        # ① SP 창(또는 초기 팝업)이 나타날 때까지 대기
        hwnd = _wait_for_window(sp_pid=sp_pid, timeout=window_timeout)
        if not hwnd:
            return False

        # ② SP 창 최대화 + Enter 반복 전송 (버전 업그레이드 등 초기 팝업 처리)
        _user32.ShowWindow(hwnd, SW_MAXIMIZE)
        _enter_loop(hwnd, duration=dialog_dismiss_secs)

        # ③ 갱신된 SP 창 핸들 확보 (팝업 닫힌 후 메인 창) + 재최대화
        hwnd = _find_sp_window(sp_pid=sp_pid) or hwnd
        _user32.ShowWindow(hwnd, SW_MAXIMIZE)

        # ④ 파일명이 창 제목에 나타날 때까지 팝업 처리하면서 대기
        _wait_with_dismiss(hwnd_sp=hwnd, seconds=project_title_timeout, keyword=spp_path.stem)

        # ⑤ 뷰포트 렌더링 대기 (팝업 처리 지속)
        _wait_with_dismiss(hwnd_sp=hwnd, seconds=load_wait)

        # ⑥ 스크린샷 캡처 — SP 닫기 전에 찍습니다
        hwnd = _find_sp_window(sp_pid=sp_pid) or hwnd
        if out_path is not None:
            # 캡처 전 SP 창을 최대화 + 최전면으로 가져옵니다
            try:
                _user32.ShowWindow(hwnd, SW_MAXIMIZE)
                _user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
            time.sleep(0.5)

            # F 키 — SP Frame All (뷰포트 전체 뷰 맞춤)
            _key(VK_F)
            time.sleep(0.05)
            _key(VK_F, True)
            time.sleep(1.5)   # Frame All 완료 대기

            img = _capture_center_square(hwnd, resolution)
            if img is not None:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                img.save(str(out_path))

        # ⑦ Ctrl+S 로 저장 (ZIP 내 thumbnail.png 갱신)
        if not save_project:
            return out_path is None or out_path.exists()

        _ctrl_s(hwnd)
        time.sleep(0.5)

        # ⑧ 저장 팝업 처리 (포맷 변환 확인 등)
        _enter_loop(hwnd, duration=5)
        _wait_with_dismiss(hwnd_sp=hwnd, seconds=10)

        return True

    except Exception:
        return False

    finally:
        # ⑨ SP 종료 (Alt+F4 → 닫기 팝업 처리)
        try:
            h = _find_sp_window(sp_pid=sp_pid)
            if h and save_project:
                _alt_f4(h)
                _wait_with_dismiss(hwnd_sp=h, seconds=8)
        except Exception:
            pass
        _kill_proc(proc, graceful_timeout=15 if save_project else 0)
