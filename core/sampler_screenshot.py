"""
core/sampler_screenshot.py — Adobe Substance 3D Sampler 스크린샷 썸네일 생성 (Windows)

처리 흐름:
  Sampler 실행 (sampler.exe <sbsar_path>)
  → 창 대기 (최대 window_timeout 초)
  → 창 최대화
  → 초기 팝업 자동 처리
  → 렌더링 대기 (load_wait 초)
  → 종료 시도 후 '취소' 입력으로 뷰포트 안정화
  → 창 가운데 기준 정사각형 스크린샷
  → Alt+F4 → '저장 안 함' 버튼 클릭으로 종료
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageGrab, ImageStat

# ── 3D Sampler 창 타이틀 키워드 ───────────────────────────────────────────────
_SAMPLER_KEYWORDS = ("Adobe Substance 3D Sampler", "Substance 3D Sampler")

# ── 저장 안 함 버튼 텍스트 후보 (소문자) ──────────────────────────────────────
_NOSAVE_TEXTS = frozenset({
    "don't save", "저장 안 함", "저장하지 않음", "아니오", "no",
    "discard", "don't save changes", "저장하지 않고 종료",
})

# ── 세션 복구 거부 버튼 텍스트 후보 (소문자) ──────────────────────────────────
_NORESTORE_TEXTS = frozenset({
    "아니요", "아니오", "no",
})

# ── 저장 다이얼로그 취소 버튼 텍스트 후보 (소문자) ────────────────────────────
_CANCEL_TEXTS = frozenset({
    "취소", "cancel",
})

# ── 일반 확인 버튼 텍스트 후보 (소문자) ───────────────────────────────────────
_OK_TEXTS = frozenset({
    "확인", "ok", "continue", "계속", "accept",
})

# ── Windows API 상수 ─────────────────────────────────────────────────────────
VK_RETURN       = 0x0D
VK_N            = 0x4E    # 'N' — 저장 안 함 단축키
VK_ESCAPE       = 0x1B    # Esc — 다이얼로그 취소 폴백
VK_MENU         = 0x12    # Alt
VK_F4           = 0x73
KEYEVENTF_KEYUP      = 0x0002
BM_CLICK             = 0x00F5
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP   = 0x0004
SW_MAXIMIZE          = 3
SW_RESTORE           = 9

if sys.platform == "win32":
    _user32   = ctypes.windll.user32
    _ENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    _ENUMCHLD = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)


# ── 창 탐색 ───────────────────────────────────────────────────────────────────

def _window_title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    _user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def _window_pid(hwnd: int) -> int:
    pid = wt.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _find_sampler_window(sampler_pid: int = 0) -> int | None:
    """3D Sampler 메인 창 핸들(HWND)을 반환합니다."""
    if sys.platform != "win32":
        return None
    found: list[int] = []

    def _cb(hwnd: int, _: int) -> bool:
        if not _user32.IsWindowVisible(hwnd):
            return True
        if sampler_pid and _window_pid(hwnd) != sampler_pid:
            return True
        if any(k in _window_title(hwnd) for k in _SAMPLER_KEYWORDS):
            found.append(hwnd)
        return True

    _user32.EnumWindows(_ENUMPROC(_cb), 0)
    return found[0] if found else None


def _wait_for_window(sampler_pid: int = 0, timeout: float = 90.0) -> int | None:
    """Sampler 창이 나타날 때까지 대기합니다."""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        hwnd = _find_sampler_window(sampler_pid)
        if hwnd:
            return hwnd
        time.sleep(1.0)
    return None


# ── 팝업 처리 ─────────────────────────────────────────────────────────────────

def _find_and_click_button(sampler_pid: int, texts: frozenset[str]) -> bool:
    """
    sampler_pid 소속 모든 가시 창의 자식 버튼 중 texts 에 일치하는 첫 번째를 클릭합니다.
    클릭 성공 시 True 반환.
    """
    all_wins: list[int] = []

    def _enum_wins(hwnd: int, _: int) -> bool:
        if _user32.IsWindowVisible(hwnd) and _window_pid(hwnd) == sampler_pid:
            all_wins.append(hwnd)
        return True

    _user32.EnumWindows(_ENUMPROC(_enum_wins), 0)

    for win_hwnd in all_wins:
        clicked: list[bool] = [False]

        def _find_btn(hwnd: int, _param: int,
                      _clicked=clicked, _texts=texts) -> bool:
            if not _user32.IsWindowVisible(hwnd):
                return True
            buf = ctypes.create_unicode_buffer(128)
            _user32.GetWindowTextW(hwnd, buf, 128)
            if buf.value.strip().lower() in _texts:
                # BM_CLICK 시도 (Win32 네이티브 버튼)
                _user32.SendMessageW(hwnd, BM_CLICK, 0, 0)
                # Qt 버튼은 BM_CLICK이 작동하지 않으므로 마우스 클릭으로 추가 시도
                rect = wt.RECT()
                _user32.GetWindowRect(hwnd, ctypes.byref(rect))
                cx = (rect.left + rect.right) // 2
                cy = (rect.top + rect.bottom) // 2
                _user32.SetCursorPos(cx, cy)
                time.sleep(0.05)
                _user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                time.sleep(0.05)
                _user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                _clicked[0] = True
                return False
            return True

        _user32.EnumChildWindows(win_hwnd, _ENUMCHLD(_find_btn), 0)
        if clicked[0]:
            return True
    return False


def _send_escape() -> None:
    """Escape 키를 전송합니다. Qt 다이얼로그에서 '아니요'/'취소'와 동일합니다."""
    _user32.keybd_event(VK_ESCAPE, 0, 0, 0)
    time.sleep(0.05)
    _user32.keybd_event(VK_ESCAPE, 0, KEYEVENTF_KEYUP, 0)


def _dismiss_open_popups(sampler_pid: int, seconds: float = 8.0) -> None:
    """
    Sampler 시작 직후 세션 복구 팝업 등을 닫습니다.

    Qt 모달 다이얼로그에서 Escape = '아니요'/'취소'이므로
    Escape 키를 우선 전송하고 버튼 탐색을 병행합니다.
    """
    t0 = time.perf_counter()
    hwnd = _find_sampler_window(sampler_pid)
    while time.perf_counter() - t0 < seconds:
        if hwnd:
            try:
                _user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
            time.sleep(0.1)
        # Escape = Qt '아니요' (세션 복구 거부)
        _send_escape()
        time.sleep(0.1)
        # 버튼 텍스트로도 추가 시도
        _find_and_click_button(sampler_pid, _NORESTORE_TEXTS)
        time.sleep(0.5)
        updated = _find_sampler_window(sampler_pid)
        if updated:
            hwnd = updated


def _dismiss_blocking_dialogs(sampler_pid: int, timeout: float = 8.0) -> bool:
    """
    스크린샷 직전, 뷰포트를 가리는 다이얼로그(세션 복구 등)를 닫습니다.
    Escape + 버튼 클릭을 조합하며, 하나라도 닫으면 True 를 반환합니다.
    """
    hwnd = _find_sampler_window(sampler_pid)
    t0 = time.perf_counter()
    dismissed = False
    while time.perf_counter() - t0 < timeout:
        if hwnd:
            try:
                _user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
            time.sleep(0.1)
        # Escape 우선 (Qt '아니요')
        _send_escape()
        time.sleep(0.1)
        if _find_and_click_button(sampler_pid, _NORESTORE_TEXTS):
            dismissed = True
            time.sleep(0.3)
        else:
            break
        updated = _find_sampler_window(sampler_pid)
        if updated:
            hwnd = updated
    return dismissed


def _cancel_close_dialog(sampler_pid: int, timeout: float = 8.0) -> bool:
    """
    저장 다이얼로그에서 '취소' 버튼을 클릭해 Sampler 를 열린 상태로 유지합니다.
    Qt 버튼은 BM_CLICK 이 통하지 않을 수 있으므로 Escape 키를 폴백으로 사용합니다.
    """
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        hwnd = _find_sampler_window(sampler_pid)
        if hwnd:
            try:
                _user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
        time.sleep(0.1)
        _send_escape()
        time.sleep(0.3)
        if _find_and_click_button(sampler_pid, _CANCEL_TEXTS):
            return True
        time.sleep(0.3)
    # 폴백: Escape 키 전송 (Qt 다이얼로그에서 취소와 동일)
    hwnd = _find_sampler_window(sampler_pid)
    if hwnd:
        try:
            _user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
    time.sleep(0.1)
    _user32.keybd_event(VK_ESCAPE, 0, 0, 0)
    time.sleep(0.05)
    _user32.keybd_event(VK_ESCAPE, 0, KEYEVENTF_KEYUP, 0)
    return False


def _close_without_saving(sampler_pid: int, timeout: float = 8.0) -> None:
    """
    Alt+F4 후 나타나는 저장 다이얼로그에서 '저장 안 함' 버튼을 클릭합니다.
    버튼을 찾지 못한 경우 'N' 키를 전송합니다.
    """
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        if _find_and_click_button(sampler_pid, _NOSAVE_TEXTS):
            return
        time.sleep(0.3)

    # 폴백: 'N' 키 전송
    _user32.keybd_event(VK_N, 0, 0, 0)
    time.sleep(0.05)
    _user32.keybd_event(VK_N, 0, KEYEVENTF_KEYUP, 0)


# ── 스크린샷 ─────────────────────────────────────────────────────────────────

def _is_blank_image(img: Image.Image, threshold: float = 235.0) -> bool:
    """
    이미지가 흰 구(재질 미로드 상태)인지 확인합니다.
    그레이스케일 평균 밝기가 threshold 이상이면 True 를 반환합니다.
    """
    stat = ImageStat.Stat(img.convert("L"))
    return stat.mean[0] >= threshold


def _capture_center_square(hwnd: int, resolution: int) -> Image.Image | None:
    """
    전체 화면을 캡처한 뒤 화면 중심 기준 80% 영역을 정사각형으로 크롭합니다.
    """
    shot = ImageGrab.grab()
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


# ── 뷰포트 리프레시 ───────────────────────────────────────────────────────────

def _refresh_viewport(hwnd: int, wait: float = 1.5) -> None:
    """창을 최대화 상태로 유지하고 포그라운드로 올린 뒤 렌더링 완료를 기다립니다."""
    try:
        _user32.ShowWindow(hwnd, SW_MAXIMIZE)
        _user32.SetForegroundWindow(hwnd)
    except Exception:
        pass
    time.sleep(wait)


# ── 키보드 자동화 ─────────────────────────────────────────────────────────────

def _alt_f4(hwnd: int) -> None:
    _user32.SetForegroundWindow(hwnd)
    time.sleep(0.3)
    _user32.keybd_event(VK_MENU, 0, 0, 0)
    _user32.keybd_event(VK_F4,   0, 0, 0)
    _user32.keybd_event(VK_F4,   0, KEYEVENTF_KEYUP, 0)
    _user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)


def _kill_proc(proc: subprocess.Popen) -> None:
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


# ── 공개 API ─────────────────────────────────────────────────────────────────

def capture_sbsar_thumbnail(
    sampler_app:    Path,
    sbsar_path:     Path,
    output_path:    Path,
    resolution:     int   = 512,
    load_wait:      float = 80.0,
    window_timeout: float = 90.0,
) -> bool:
    """
    3D Sampler에서 SBSAR 파일을 열고 중앙 스크린샷을 찍어 output_path에 저장합니다.

    Parameters
    ----------
    sampler_app : Path
        3D Sampler 실행 파일 경로
    sbsar_path : Path
        열 SBSAR 파일 경로
    output_path : Path
        스크린샷을 저장할 PNG 경로
    resolution : int
        출력 이미지 크기 (정사각형 픽셀)
    load_wait : float
        창이 나타난 후 재질 렌더링 대기 시간(초). 복잡한 재질은 길게 설정.
    window_timeout : float
        창이 나타날 때까지 최대 대기 시간(초)

    Returns
    -------
    bool
        스크린샷이 저장된 경우 True
    """
    if sys.platform != "win32":
        return False
    if not sampler_app.exists():
        return False
    if not sbsar_path.exists():
        return False

    try:
        proc = subprocess.Popen(
            [str(sampler_app), str(sbsar_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return False

    sampler_pid = proc.pid

    try:
        # ① 창 대기
        hwnd = _wait_for_window(sampler_pid=sampler_pid, timeout=window_timeout)
        if not hwnd:
            return False

        # ② 최대화
        _user32.ShowWindow(hwnd, SW_MAXIMIZE)

        # ③ 초기 팝업 처리 (파일 버전 변환 등)
        _dismiss_open_popups(sampler_pid, seconds=5.0)

        # ④ 갱신된 창 핸들 확보 + 재최대화
        hwnd = _find_sampler_window(sampler_pid) or hwnd
        _user32.ShowWindow(hwnd, SW_MAXIMIZE)

        # ⑤ 재질 렌더링 대기 (load_wait 초)
        time.sleep(load_wait)

        # ⑤-b 렌더링 대기 중 나타난 블로킹 다이얼로그(세션 복구 등) 닫기
        if _dismiss_blocking_dialogs(sampler_pid, timeout=5.0):
            hwnd = _find_sampler_window(sampler_pid) or hwnd
            time.sleep(3.0)

        # ⑥ 스크린샷 직전 팝업 최종 확인 후 제거
        hwnd = _find_sampler_window(sampler_pid) or hwnd
        if not hwnd:
            return False
        if hwnd:
            try:
                _user32.SetForegroundWindow(hwnd)
            except Exception:
                pass
            time.sleep(0.2)
        _send_escape()
        time.sleep(0.2)
        _find_and_click_button(sampler_pid, _NORESTORE_TEXTS)
        time.sleep(0.5)

        hwnd = _find_sampler_window(sampler_pid) or hwnd
        _refresh_viewport(hwnd)
        time.sleep(2.0)

        # ⑦ 종료 시도 → '취소' 입력으로 Sampler 를 열린 상태로 유지
        #    저장 다이얼로그가 나타난 뒤 닫히면 뷰포트 렌더링이 안정화됩니다.
        hwnd = _find_sampler_window(sampler_pid) or hwnd
        _alt_f4(hwnd)
        time.sleep(1.5)   # 저장 다이얼로그 출현 대기
        _cancel_close_dialog(sampler_pid, timeout=8.0)
        time.sleep(2.0)   # 다이얼로그 닫힌 후 뷰포트 안정화

        # ⑧ 스크린샷
        hwnd = _find_sampler_window(sampler_pid) or hwnd
        if not hwnd:
            return False
        _refresh_viewport(hwnd)
        img = _capture_center_square(hwnd, resolution)
        if img is None:
            return False

        # 흰 구(재질 미로드) 감지 시 추가 대기 후 1회 재시도
        if _is_blank_image(img):
            time.sleep(load_wait * 0.5)
            hwnd = _find_sampler_window(sampler_pid) or hwnd
            _refresh_viewport(hwnd)
            retry = _capture_center_square(hwnd, resolution)
            if retry is not None:
                img = retry

        output_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(output_path))

        # ⑨ Alt+F4 → '저장 안 함' 으로 종료
        hwnd = _find_sampler_window(sampler_pid) or hwnd
        if hwnd:
            _alt_f4(hwnd)
            time.sleep(1.0)   # 저장 다이얼로그 출현 대기
            _close_without_saving(sampler_pid, timeout=1.0)

        return output_path.exists()

    except Exception:
        return False

    finally:
        # ⑧ 프로세스 강제 종료 (저장 다이얼로그 없이 즉시 종료)
        _kill_proc(proc)
