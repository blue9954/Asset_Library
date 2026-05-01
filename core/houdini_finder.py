"""
core/houdini_finder.py — Houdini 설치 경로 자동 탐색

탐색 우선순위:
  1. config.json 의 houdini_path (파일 또는 디렉토리)
  2. 환경변수 HFS ($HFS/bin/houdini.exe)
  3. Windows 레지스트리 (Side Effects Software)
  4. 표준 설치 경로 후보 (Program Files/Side Effects Software/Houdini X.X.X/bin)
  5. PATH 환경 변수
  6. 모두 실패 → None 반환
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_EXE = "houdini.exe" if sys.platform == "win32" else "houdini"

# 최신 버전부터 내림차순
_VERSIONS = [f"{major}.{minor}.{patch}"
             for major in range(22, 18, -1)
             for minor in range(9, -1, -1)
             for patch in range(999, -1, -100)]


def _exe_in(directory: Path) -> bool:
    return (directory / _EXE).exists()


# ── 환경변수 HFS ──────────────────────────────────────────────────────────────
def _find_via_hfs() -> Path | None:
    hfs = os.environ.get("HFS", "")
    if hfs:
        p = Path(hfs) / "bin" / _EXE
        if p.exists():
            return p
    return None


# ── 레지스트리 탐색 (Windows 전용) ───────────────────────────────────────────
def _find_via_registry() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg
        keys = [
            r"SOFTWARE\Side Effects Software",
            r"SOFTWARE\WOW6432Node\Side Effects Software",
        ]
        for key_path in keys:
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, key_path) as root_key:
                        i = 0
                        while True:
                            try:
                                sub = winreg.EnumKey(root_key, i)
                                with winreg.OpenKey(root_key, sub) as sub_key:
                                    try:
                                        val, _ = winreg.QueryValueEx(sub_key, "InstallPath")
                                        p = Path(str(val)) / "bin" / _EXE
                                        if p.exists():
                                            return p
                                    except FileNotFoundError:
                                        pass
                                i += 1
                            except OSError:
                                break
                except FileNotFoundError:
                    pass
    except Exception:
        pass
    return None


# ── 표준 설치 경로 후보 ───────────────────────────────────────────────────────
def _standard_candidates() -> list[Path]:
    if sys.platform == "win32":
        roots = [
            Path(os.environ.get("ProgramFiles",      r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        ]
        result: list[Path] = []
        for root in roots:
            hou_root = root / "Side Effects Software"
            if not hou_root.exists():
                continue
            # 설치된 버전 폴더를 직접 탐색 (버전명 예측 불필요)
            try:
                for entry in sorted(hou_root.iterdir(), reverse=True):
                    if entry.is_dir() and entry.name.lower().startswith("houdini"):
                        p = entry / "bin" / _EXE
                        if p.exists():
                            result.append(p)
            except OSError:
                pass
        return result
    return []


# ── PATH 탐색 ─────────────────────────────────────────────────────────────────
def _find_via_path() -> Path | None:
    import shutil
    found = shutil.which(_EXE)
    return Path(found) if found else None


# ── 공개 API ──────────────────────────────────────────────────────────────────
def find_houdini(houdini_path: str = "") -> Path | None:
    """
    Houdini 실행 파일 경로를 탐색합니다.

    Parameters
    ----------
    houdini_path : str
        config 에 저장된 경로. 파일 또는 디렉토리 모두 허용.
        비어 있으면 자동 탐색합니다.

    Returns
    -------
    Path | None
        houdini 실행 파일 경로. 탐색 실패 시 None.
    """
    if houdini_path:
        p = Path(houdini_path)
        if p.is_file():
            return p
        if p.is_dir() and _exe_in(p):
            return p / _EXE

    result = _find_via_hfs()
    if result:
        return result

    result = _find_via_registry()
    if result:
        return result

    for candidate in _standard_candidates():
        if candidate.exists():
            return candidate

    return _find_via_path()
