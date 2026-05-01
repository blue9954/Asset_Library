"""
core/sp_finder.py — Adobe Substance 3D Painter 설치 경로 자동 탐색

탐색 우선순위:
  1. config.sp_install_path (사용자 지정)
  2. Windows 레지스트리 (Adobe / 구버전 Allegorithmic)
  3. 표준 설치 경로 후보
  4. PATH 환경 변수
  5. 모두 실패 → None 반환
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

# ──────────────────────────────────────────────────
# 데이터 클래스
# ──────────────────────────────────────────────────
@dataclass(frozen=True)
class SPToolPaths:
    sp_app:    Path   # "Adobe Substance 3D Painter.exe"
    sp_python: Path   # SP 번들 Python (substance_painter 모듈 포함)

    def validate(self) -> list[str]:
        """존재하지 않는 경로 목록 반환. 빈 리스트 = 모두 정상."""
        missing = []
        for name, path in [("sp_app", self.sp_app), ("sp_python", self.sp_python)]:
            if not path.exists():
                missing.append(f"{name}: {path}")
        return missing

    def has_app(self) -> bool:
        return self.sp_app.exists()


# ──────────────────────────────────────────────────
# 내부 헬퍼
# ──────────────────────────────────────────────────
_SP_APP_NAMES: dict[str, tuple[str, ...]] = {
    "win32":  (
        "Adobe Substance 3D Painter.exe",
        "Substance Painter.exe",
    ),
    "darwin": (
        "Adobe Substance 3D Painter",
        "Substance Painter",
    ),
    "linux": (
        "Adobe_Substance_3D_Painter",
        "Substance_Painter",
        "substance-painter",
    ),
}

_PYTHON_CANDIDATES: tuple[str, ...] = (
    "Python/python.exe",   # Windows 표준
    "Python/python",       # macOS/Linux
    "python.exe",
    "python",
)


def _find_sp_app(install_dir: Path) -> Path:
    platform_key = sys.platform if sys.platform in _SP_APP_NAMES else "linux"
    candidates = _SP_APP_NAMES[platform_key]
    for name in candidates:
        p = install_dir / name
        if p.exists():
            return p
    return install_dir / candidates[0]   # 미발견 시 best-guess


def _find_sp_python(install_dir: Path) -> Path:
    for rel in _PYTHON_CANDIDATES:
        p = install_dir / rel
        if p.exists():
            return p
    return install_dir / _PYTHON_CANDIDATES[0]


def _has_sp_app(path: Path) -> bool:
    platform_key = sys.platform if sys.platform in _SP_APP_NAMES else "linux"
    return any((path / name).exists() for name in _SP_APP_NAMES[platform_key])


def _make_paths(install_dir: Path) -> SPToolPaths:
    return SPToolPaths(
        sp_app    = _find_sp_app(install_dir),
        sp_python = _find_sp_python(install_dir),
    )


# ──────────────────────────────────────────────────
# 레지스트리 탐색 (Windows 전용)
# ──────────────────────────────────────────────────
_REGISTRY_KEYS = [
    r"SOFTWARE\Adobe\Adobe Substance 3D Painter",
    r"SOFTWARE\WOW6432Node\Adobe\Adobe Substance 3D Painter",
    r"SOFTWARE\Allegorithmic\Substance Painter",
    r"SOFTWARE\WOW6432Node\Allegorithmic\Substance Painter",
]
_REGISTRY_VALUE_NAMES = ("InstallPath", "Path", "InstallDir", "")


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
                                if _has_sp_app(candidate):
                                    return candidate
                            except FileNotFoundError:
                                continue
                except FileNotFoundError:
                    continue
    except Exception:
        pass
    return None


# ──────────────────────────────────────────────────
# 표준 설치 경로 후보
# ──────────────────────────────────────────────────
def _standard_candidates() -> list[Path]:
    if sys.platform == "win32":
        program_files = [
            Path(os.environ.get("ProgramFiles",       r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)",  r"C:\Program Files (x86)")),
        ]
        names = [
            "Adobe/Adobe Substance 3D Painter",
            "Adobe Substance 3D/Adobe Substance 3D Painter",
            "Allegorithmic/Substance Painter",
        ]
        return [pf / name for pf in program_files for name in names]

    if sys.platform == "darwin":
        return [
            Path("/Applications/Adobe Substance 3D Painter.app/Contents/MacOS"),
            Path("/Applications/Substance Painter.app/Contents/MacOS"),
        ]

    return [
        Path("/opt/Adobe/Adobe_Substance_3D_Painter"),
        Path(os.path.expanduser("~/.local/share/Adobe/Substance 3D Painter")),
    ]


# ──────────────────────────────────────────────────
# PATH 탐색
# ──────────────────────────────────────────────────
def _find_via_path() -> Path | None:
    import shutil
    for name in ("Adobe Substance 3D Painter", "substance-painter", "substance_painter"):
        found = shutil.which(name)
        if found:
            return Path(found).parent
    return None


# ──────────────────────────────────────────────────
# 공개 API
# ──────────────────────────────────────────────────
def find_sp_paths(sp_install_path: str = "") -> SPToolPaths | None:
    """
    SP 설치 경로를 탐색하여 SPToolPaths 를 반환합니다.

    Parameters
    ----------
    sp_install_path : str
        config 에 저장된 경로. 비어 있으면 자동 탐색합니다.

    Returns
    -------
    SPToolPaths | None
        탐색 성공 시 SPToolPaths, 모두 실패 시 None.
    """
    if sp_install_path:
        p = Path(sp_install_path)
        if _has_sp_app(p):
            return _make_paths(p)

    reg = _find_via_registry()
    if reg:
        return _make_paths(reg)

    for candidate in _standard_candidates():
        if _has_sp_app(candidate):
            return _make_paths(candidate)

    path_dir = _find_via_path()
    if path_dir:
        return _make_paths(path_dir)

    return None


def make_paths_from_dir(install_dir: str | Path) -> SPToolPaths:
    """사용자가 수동 선택한 폴더로 SPToolPaths 를 조립합니다."""
    return _make_paths(Path(install_dir))
