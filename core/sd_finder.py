"""
core/sd_finder.py — Substance Designer 설치 경로 자동 탐색

탐색 우선순위:
  1. config.json 의 sd_install_path
  2. Windows 레지스트리 (Allegorithmic / Adobe)
  3. 표준 설치 경로 후보
  4. PATH 환경 변수
  5. 모두 실패 → None 반환 (UI 에서 수동 선택)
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
class SDToolPaths:
    sbsrender:   Path
    sbscooker:   Path
    sbsupdater:  Path
    sd_packages: Path   # resources/packages — sbsupdater 의 presets-path
    sd_app:      Path   # Substance Designer 메인 실행 파일

    def validate(self) -> list[str]:
        """존재하지 않는 경로 목록 반환. 빈 리스트 = 모두 정상."""
        missing = []
        for name, path in [
            ("sbsrender",  self.sbsrender),
            ("sbscooker",  self.sbscooker),
            ("sbsupdater", self.sbsupdater),
            ("sd_packages",self.sd_packages),
            ("sd_app",     self.sd_app),
        ]:
            if not path.exists():
                missing.append(f"{name}: {path}")
        return missing


# ──────────────────────────────────────────────────
# 내부 헬퍼
# ──────────────────────────────────────────────────
_EXE_NAMES = ("sbsrender.exe", "sbsrender")   # Windows / macOS·Linux

# SD 메인 애플리케이션 실행 파일 이름 후보 (버전별, 우선순위 순)
_SD_APP_NAMES: dict[str, tuple[str, ...]] = {
    "win32":  (
        "Adobe Substance 3D Designer.exe",
        "Substance Designer.exe",
    ),
    "darwin": (
        "Adobe Substance 3D Designer",
        "Substance Designer",
    ),
    "linux": (
        "Adobe_Substance_3D_Designer",
        "Substance_Designer",
        "substance-designer",
    ),
}


def _find_sd_app(install_dir: Path) -> Path:
    """SD 메인 실행 파일을 탐색합니다. 없으면 가장 유력한 이름으로 경로를 반환합니다."""
    platform_key = sys.platform if sys.platform in _SD_APP_NAMES else "linux"
    candidates = _SD_APP_NAMES[platform_key]
    for name in candidates:
        p = install_dir / name
        if p.exists():
            return p
    return install_dir / candidates[0]   # 미발견 시 best-guess (exists() = False)


def _make_paths(install_dir: Path) -> SDToolPaths:
    """설치 폴더로부터 SDToolPaths 를 조립합니다."""
    bin_dir = install_dir

    return SDToolPaths(
        sbsrender   = bin_dir / "sbsrender.exe"   if sys.platform == "win32" else bin_dir / "sbsrender",
        sbscooker   = bin_dir / "sbscooker.exe"   if sys.platform == "win32" else bin_dir / "sbscooker",
        sbsupdater  = bin_dir / "sbsupdater.exe"  if sys.platform == "win32" else bin_dir / "sbsupdater",
        sd_packages = install_dir / "resources" / "packages",
        sd_app      = _find_sd_app(install_dir),
    )


def _has_sbsrender(path: Path) -> bool:
    return any((path / name).exists() for name in _EXE_NAMES)


# ──────────────────────────────────────────────────
# 레지스트리 탐색 (Windows 전용)
# ──────────────────────────────────────────────────
_REGISTRY_KEYS = [
    # Adobe Substance 3D Designer (2022+)
    r"SOFTWARE\Adobe\Adobe Substance 3D Designer",
    r"SOFTWARE\WOW6432Node\Adobe\Adobe Substance 3D Designer",
    # 구버전 Allegorithmic
    r"SOFTWARE\Allegorithmic\Substance Designer",
    r"SOFTWARE\WOW6432Node\Allegorithmic\Substance Designer",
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
                                if _has_sbsrender(candidate):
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
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        ]
        names = [
            "Adobe/Adobe Substance 3D Designer",
            "Adobe Substance 3D/Adobe Substance 3D Designer",
            "Allegorithmic/Substance Designer",
            "Allegorithmic/Substance Automation Toolkit",
        ]
        return [pf / name for pf in program_files for name in names]

    if sys.platform == "darwin":
        return [
            Path("/Applications/Adobe Substance 3D Designer.app/Contents/MacOS"),
            Path("/Applications/Substance Designer.app/Contents/MacOS"),
        ]

    # Linux
    return [
        Path("/opt/Adobe/Adobe_Substance_3D_Designer"),
        Path("/opt/Allegorithmic/Substance_Automation_Toolkit"),
        Path(os.path.expanduser("~/.local/share/Adobe/Substance 3D Designer")),
    ]


# ──────────────────────────────────────────────────
# PATH 탐색
# ──────────────────────────────────────────────────
def _find_via_path() -> Path | None:
    import shutil
    for name in _EXE_NAMES:
        found = shutil.which(name)
        if found:
            return Path(found).parent
    return None


# ──────────────────────────────────────────────────
# 공개 API
# ──────────────────────────────────────────────────
def find_sd_paths(sd_install_path: str = "") -> SDToolPaths | None:
    """
    SD 설치 경로를 탐색하여 SDToolPaths 를 반환합니다.

    Parameters
    ----------
    sd_install_path : str
        config 에 저장된 경로. 비어 있으면 자동 탐색합니다.

    Returns
    -------
    SDToolPaths | None
        탐색 성공 시 SDToolPaths, 모두 실패 시 None.
    """
    # 1. config 경로
    if sd_install_path:
        p = Path(sd_install_path)
        if _has_sbsrender(p):
            return _make_paths(p)

    # 2. 레지스트리
    reg = _find_via_registry()
    if reg:
        return _make_paths(reg)

    # 3. 표준 경로
    for candidate in _standard_candidates():
        if _has_sbsrender(candidate):
            return _make_paths(candidate)

    # 4. PATH
    path_dir = _find_via_path()
    if path_dir:
        return _make_paths(path_dir)

    return None


def make_paths_from_dir(install_dir: str | Path) -> SDToolPaths:
    """사용자가 수동 선택한 폴더로 SDToolPaths 를 조립합니다."""
    return _make_paths(Path(install_dir))
