"""
core/capture_blocker.py — 화면 캡처 프로그램 감지 및 종료 (Windows)

썸네일 생성(Win32 스크린샷) 전에 화면을 가로챌 수 있는 캡처 프로그램을
감지하고 사용자 동의 후 종료합니다.
"""
from __future__ import annotations

import subprocess
import sys

# 감지 대상 exe 이름(소문자) → 표시 이름
_CAPTURE_PROCS: dict[str, str] = {
    "obs64.exe":              "OBS Studio",
    "obs32.exe":              "OBS Studio (32비트)",
    "obs.exe":                "OBS Studio",
    "sharex.exe":             "ShareX",
    "lightshot.exe":          "Lightshot",
    "greenshot.exe":          "Greenshot",
    "snippingtool.exe":       "캡처 도구",
    "screencapturehost.exe":  "화면 캡처 호스트",
    "screenclippinghost.exe": "화면 캡처 클리핑",
    "gyazo.exe":              "Gyazo",
    "picpick.exe":            "PicPick",
    "fscapture.exe":          "FastStone Capture",
    "hypersnap.exe":          "HyperSnap",
    "screentogif.exe":        "ScreenToGif",
    "snagit32.exe":           "Snagit",
    "snagit64.exe":           "Snagit",
}


def find_running_capture_procs() -> list[tuple[int, str, str]]:
    """
    실행 중인 화면 캡처 프로그램 목록을 반환합니다.

    Returns
    -------
    list of (pid, exe_name, display_name)
    """
    if sys.platform != "win32":
        return []

    running: list[tuple[int, str, str]] = []
    try:
        result = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=5,
            encoding="utf-8",
            errors="ignore",
        )
        for line in result.stdout.splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if len(parts) < 2:
                continue
            exe_name = parts[0].strip()
            try:
                pid = int(parts[1])
            except ValueError:
                continue
            display = _CAPTURE_PROCS.get(exe_name.lower())
            if display:
                running.append((pid, exe_name, display))
    except Exception:
        pass

    return running


def terminate_procs(pids: list[int]) -> int:
    """
    지정한 PID 프로세스를 강제 종료합니다.

    Returns
    -------
    int
        종료 성공 건수
    """
    if sys.platform != "win32":
        return 0

    count = 0
    for pid in pids:
        try:
            r = subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                timeout=5,
            )
            if r.returncode == 0:
                count += 1
        except Exception:
            pass
    return count
