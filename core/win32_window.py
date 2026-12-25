"""
core/win32_window.py — GUI 캡처용 창 탐색 / 대기 헬퍼 (FBX / HIP 공용, Windows)
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
import time
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageStat

if sys.platform == "win32":
    _user32   = ctypes.windll.user32
    _ENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)


def window_title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    _user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def window_pid(hwnd: int) -> int:
    pid = wt.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def find_window(pid: int, keywords: tuple[str, ...]) -> int | None:
    """pid 소유이면서 제목에 keywords 중 하나가 있는 표시 중인 창을 찾습니다."""
    if sys.platform != "win32":
        return None
    found: list[int] = []

    def _cb(hwnd: int, _: int) -> bool:
        if _user32.IsWindowVisible(hwnd) and window_pid(hwnd) == pid:
            title = window_title(hwnd)
            if any(k in title for k in keywords):
                found.append(hwnd)
        return True

    _user32.EnumWindows(_ENUMPROC(_cb), 0)
    return found[0] if found else None


def poll_until(check: Callable[[], object], timeout: float, interval: float):
    """check() 가 참인 값을 반환하면 그 값을, 시간이 초과되면 None 을 반환합니다."""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        value = check()
        if value:
            return value
        time.sleep(interval)
    return None


def wait_for_file(path: Path, timeout: float, interval: float) -> bool:
    return bool(poll_until(path.exists, timeout, interval))


def is_blank(img: Image.Image, threshold: float = 235.0) -> bool:
    return ImageStat.Stat(img.convert("L")).mean[0] >= threshold
