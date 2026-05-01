"""
core/sd_python_exporter.py — SD 번들 Python을 이용한 텍스처 export 런처

SD의 --headless --python-script 플래그가 아닌,
SD 설치 폴더의 번들 Python 인터프리터를 직접 실행합니다.
  Windows: <SD_install>/Python/python.exe
  macOS/Linux: <SD_install>/Python/python 또는 <SD_install>/python

SD 번들 Python에는 `sd` 모듈(Substance Automation Toolkit SDK)이
site-packages에 포함되어 있어, SD 애플리케이션 프로세스 없이도
SBS 파일을 로드·렌더링할 수 있습니다.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

# SD Python SDK 스크립트 위치 (프로젝트 루트)
_SCRIPT_PATH = Path(__file__).parent.parent / "sd_export_textures.py"

_PYTHON_CANDIDATES: tuple[str, ...] = (
    "Python/python.exe",   # Windows 표준
    "Python/python",       # macOS/Linux
    "python.exe",          # 일부 구버전 배치
    "python",
)


def _find_sd_python(sd_app: Path) -> Path | None:
    """SD 설치 폴더에서 번들 Python 실행 파일을 찾습니다."""
    install_dir = sd_app.parent
    for rel in _PYTHON_CANDIDATES:
        candidate = install_dir / rel
        if candidate.exists():
            return candidate
    return None


def export_via_sd(
    sd_app: Path,
    sbs_path: Path,
    output_dir: Path,
    resolution: int = 512,
    timeout: int = 300,
) -> list[Path]:
    """
    SD 번들 Python으로 sd_export_textures.py를 실행해
    SBS 파일의 텍스처를 output_dir에 export합니다.

    Parameters
    ----------
    sd_app : Path
        SD 메인 실행 파일 (예: "Adobe Substance 3D Designer.exe").
        같은 폴더의 Python/ 디렉터리에서 번들 Python을 찾습니다.
    sbs_path : Path
        처리할 SBS 파일 경로
    output_dir : Path
        텍스처를 저장할 폴더 (없으면 생성)
    resolution : int
        출력 해상도 (256, 512, 1024)
    timeout : int
        Python 프로세스 최대 대기 시간(초)

    Returns
    -------
    list[Path]
        export된 텍스처 파일 경로 목록. 실패 시 빈 리스트.
    """
    if not _SCRIPT_PATH.exists():
        return []

    python_exe = _find_sd_python(sd_app)
    if python_exe is None:
        return []

    stem = sbs_path.stem

    tmp_fd = tempfile.NamedTemporaryFile(
        suffix=".json", delete=False, mode="w", encoding="utf-8"
    )
    result_json_path = Path(tmp_fd.name)
    tmp_fd.write("{}")
    tmp_fd.close()

    try:
        cmd = [
            str(python_exe),
            str(_SCRIPT_PATH),
            "--",
            str(sbs_path),
            str(output_dir),
            stem,
            str(resolution),
            str(result_json_path),
        ]

        subprocess.run(
            cmd,
            timeout=timeout,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        if not result_json_path.exists():
            return []

        data = json.loads(result_json_path.read_text(encoding="utf-8"))
        return [Path(p) for p in data.get("exported", []) if Path(p).exists()]

    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError, ValueError):
        return []
    finally:
        try:
            result_json_path.unlink(missing_ok=True)
        except OSError:
            pass
