"""
core/sampler_finder.py — Adobe Substance 3D Sampler sbsrender 경로 자동 탐색

탐색 우선순위:
  1. config.sampler_install_path (사용자 지정)
  2. Windows 레지스트리 (Adobe Substance 3D Sampler)
  3. 표준 설치 경로 후보
  4. PATH 환경 변수
  5. 모두 실패 → None 반환
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_EXE_NAMES = ("sbsrender.exe", "sbsrender")

# 3D Sampler 메인 실행 파일 이름 후보
_SAMPLER_APP_NAMES: dict[str, tuple[str, ...]] = {
    "win32": (
        "Adobe Substance 3D Sampler.exe",
        "Substance 3D Sampler.exe",
    ),
    "darwin": (
        "Adobe Substance 3D Sampler",
        "Substance 3D Sampler",
    ),
    "linux": (
        "Adobe_Substance_3D_Sampler",
        "substance-3d-sampler",
    ),
}

_REGISTRY_KEYS = [
    r"SOFTWARE\Adobe\Adobe Substance 3D Sampler",
    r"SOFTWARE\WOW6432Node\Adobe\Adobe Substance 3D Sampler",
]
_REGISTRY_VALUE_NAMES = ("InstallPath", "Path", "InstallDir", "")


def _has_sbsrender(path: Path) -> bool:
    return any((path / name).exists() for name in _EXE_NAMES)


def _sbsrender_in(install_dir: Path) -> Path:
    exe = "sbsrender.exe" if sys.platform == "win32" else "sbsrender"
    return install_dir / exe


def _find_via_registry() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg
        for key_path in _REGISTRY_KEYS:
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, key_path) as key:
                        for value_name in _REGISTRY_VALUE_NAMES:
                            try:
                                val, _ = winreg.QueryValueEx(key, value_name)
                                candidate = Path(str(val))
                                if _has_sbsrender(candidate):
                                    return candidate
                            except FileNotFoundError:
                                continue
                except FileNotFoundError:
                    continue
    except Exception:
        pass
    return None


def _standard_candidates() -> list[Path]:
    if sys.platform == "win32":
        program_files = [
            Path(os.environ.get("ProgramFiles",       r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)",  r"C:\Program Files (x86)")),
        ]
        names = [
            "Adobe/Adobe Substance 3D Sampler",
            "Adobe Substance 3D/Adobe Substance 3D Sampler",
        ]
        return [pf / name for pf in program_files for name in names]

    if sys.platform == "darwin":
        return [
            Path("/Applications/Adobe Substance 3D Sampler.app/Contents/MacOS"),
        ]

    return [
        Path("/opt/Adobe/Adobe_Substance_3D_Sampler"),
        Path(os.path.expanduser("~/.local/share/Adobe/Substance 3D Sampler")),
    ]


def _find_via_path() -> Path | None:
    import shutil
    for name in _EXE_NAMES:
        found = shutil.which(name)
        if found:
            p = Path(found).parent
            # SD sbsrender 와 구별하기 위해 "Sampler" 가 경로에 있는지 확인
            if "sampler" in str(p).lower():
                return p
    return None


def _find_sampler_app_in(install_dir: Path) -> Path | None:
    """설치 폴더에서 3D Sampler 메인 실행 파일을 찾습니다."""
    platform_key = sys.platform if sys.platform in _SAMPLER_APP_NAMES else "linux"
    for name in _SAMPLER_APP_NAMES[platform_key]:
        p = install_dir / name
        if p.exists():
            return p
    return None


def find_sampler_app(sampler_install_path: str = "") -> Path | None:
    """
    3D Sampler 메인 실행 파일 경로를 반환합니다.

    Parameters
    ----------
    sampler_install_path : str
        config 에 저장된 Sampler 설치 폴더. 비어 있으면 자동 탐색합니다.

    Returns
    -------
    Path | None
        실행 파일 경로, 찾지 못하면 None.
    """
    if sampler_install_path:
        p = Path(sampler_install_path)
        app = _find_sampler_app_in(p)
        if app:
            return app

    reg = _find_via_registry()
    if reg:
        app = _find_sampler_app_in(reg)
        if app:
            return app

    for candidate in _standard_candidates():
        if _has_sbsrender(candidate):
            app = _find_sampler_app_in(candidate)
            if app:
                return app

    return None


def find_sampler_sbsrender(sampler_install_path: str = "") -> Path | None:
    """
    Substance 3D Sampler 의 sbsrender 실행 파일 경로를 반환합니다.

    Parameters
    ----------
    sampler_install_path : str
        config 에 저장된 Sampler 설치 폴더. 비어 있으면 자동 탐색합니다.

    Returns
    -------
    Path | None
        sbsrender 실행 파일 경로, 찾지 못하면 None.
    """
    # 1. 사용자 지정 경로
    if sampler_install_path:
        p = Path(sampler_install_path)
        if _has_sbsrender(p):
            return _sbsrender_in(p)

    # 2. 레지스트리
    reg = _find_via_registry()
    if reg:
        return _sbsrender_in(reg)

    # 3. 표준 경로
    for candidate in _standard_candidates():
        if _has_sbsrender(candidate):
            return _sbsrender_in(candidate)

    # 4. PATH
    path_dir = _find_via_path()
    if path_dir:
        return _sbsrender_in(path_dir)

    return None
