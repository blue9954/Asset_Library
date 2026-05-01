"""
core/blender_finder.py — Blender 설치 경로 자동 탐색

탐색 우선순위:
  1. config.json 의 blender_path (파일 또는 디렉토리)
  2. Windows 레지스트리 (HKLM/HKCU BlenderFoundation)
  3. 표준 설치 경로 후보 (Program Files\Blender Foundation\Blender X.Y)
  4. PATH 환경 변수
  5. 모두 실패 → None 반환
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_EXE = "blender.exe" if sys.platform == "win32" else "blender"

# 최신 버전부터 내림차순으로 시도
_VERSIONS = [f"4.{m}" for m in range(9, -1, -1)] + [f"3.{m}" for m in range(6, -1, -1)]


def _exe_in(directory: Path) -> bool:
    return (directory / _EXE).exists()


# ──────────────────────────────────────────────────
# 레지스트리 탐색 (Windows 전용)
# ──────────────────────────────────────────────────
def _find_via_registry() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg
        keys = [
            r"SOFTWARE\BlenderFoundation",
            r"SOFTWARE\WOW6432Node\BlenderFoundation",
        ]
        for key_path in keys:
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, key_path) as key:
                        try:
                            val, _ = winreg.QueryValueEx(key, "Install_Dir")
                            p = Path(str(val))
                            if _exe_in(p):
                                return p / _EXE
                        except FileNotFoundError:
                            pass
                except FileNotFoundError:
                    pass
    except Exception:
        pass
    return None


# ──────────────────────────────────────────────────
# 표준 설치 경로 후보
# ──────────────────────────────────────────────────
def _standard_candidates() -> list[Path]:
    if sys.platform == "win32":
        roots = [
            Path(os.environ.get("ProgramFiles",      r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        ]
        result: list[Path] = []
        for root in roots:
            bf = root / "Blender Foundation"
            for version in _VERSIONS:
                p = bf / f"Blender {version}"
                if _exe_in(p):
                    result.append(p / _EXE)
            # 버전 하위 폴더 없이 직접 설치된 경우
            if _exe_in(bf):
                result.append(bf / _EXE)
        return result

    if sys.platform == "darwin":
        return [Path("/Applications/Blender.app/Contents/MacOS") / _EXE]

    return [
        Path("/usr/bin") / _EXE,
        Path("/usr/local/bin") / _EXE,
        Path(os.path.expanduser("~/.local/bin")) / _EXE,
    ]


# ──────────────────────────────────────────────────
# PATH 탐색
# ──────────────────────────────────────────────────
def _find_via_path() -> Path | None:
    import shutil
    found = shutil.which(_EXE)
    return Path(found) if found else None


# ──────────────────────────────────────────────────
# 공개 API
# ──────────────────────────────────────────────────
def find_blender(blender_path: str = "") -> Path | None:
    """
    blender 실행 파일 경로를 탐색합니다.

    Parameters
    ----------
    blender_path : str
        config 에 저장된 경로. 파일 또는 디렉토리 모두 허용.
        비어 있으면 자동 탐색합니다.

    Returns
    -------
    Path | None
        blender 실행 파일 경로. 탐색 실패 시 None.
    """
    # 1. config 경로
    if blender_path:
        p = Path(blender_path)
        if p.is_file():
            return p
        if p.is_dir() and _exe_in(p):
            return p / _EXE

    # 2. 레지스트리
    reg = _find_via_registry()
    if reg:
        return reg

    # 3. 표준 설치 경로
    for candidate in _standard_candidates():
        if candidate.exists():
            return candidate

    # 4. PATH
    return _find_via_path()
