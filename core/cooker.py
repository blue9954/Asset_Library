"""
core/cooker.py — sbscooker.exe 래퍼

SBS → SBSAR 컴파일을 수행합니다.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from .writable import make_writable


class CookerError(RuntimeError):
    """sbscooker 실행 실패 시 발생합니다."""


def cook_to_sbsar(
    sbscooker: Path,
    sbs_path: Path,
    output_dir: Path,
    timeout: int = 180,
) -> Path:
    """
    sbscooker 로 .sbs 파일을 .sbsar 로 컴파일합니다.

    Parameters
    ----------
    sbscooker : Path
        sbscooker.exe 경로
    sbs_path : Path
        컴파일할 .sbs 파일 경로
    output_dir : Path
        .sbsar 저장 폴더 (없으면 자동 생성)
    timeout : int
        타임아웃 (초)

    Returns
    -------
    Path
        생성된 .sbsar 파일 경로

    Raises
    ------
    CookerError
        실행 실패, 타임아웃, 출력 파일 미생성 시
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    make_writable(output_dir / f"{sbs_path.stem}.sbsar")

    cmd = [
        str(sbscooker),
        "--inputs",      str(sbs_path),
        "--output-path", str(output_dir),
    ]
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise CookerError(f"sbscooker 타임아웃 ({timeout}s): {sbs_path.name}") from exc
    except OSError as exc:
        raise CookerError(f"sbscooker 실행 실패: {exc}") from exc

    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise CookerError(
            f"sbscooker 오류 (code {result.returncode}): {detail}"
        )

    # 생성된 .sbsar 탐색
    sbsar_files = sorted(output_dir.glob("*.sbsar"))
    if not sbsar_files:
        raise CookerError(
            f"sbscooker 완료 후 .sbsar 파일을 찾을 수 없습니다: {output_dir}"
        )

    # stem 이 일치하는 파일 우선, 없으면 첫 번째
    for f in sbsar_files:
        if f.stem == sbs_path.stem:
            return f
    return sbsar_files[0]


def resolve_sbsar_output_dir(
    sbs_path: Path,
    output_mode: str,
    custom_output: str,
) -> Path:
    """
    SBSAR 출력 폴더를 결정합니다.

    Parameters
    ----------
    sbs_path : Path
        원본 SBS 파일 경로
    output_mode : str
        "same_as_sbs" 또는 "custom"
    custom_output : str
        output_mode == "custom" 일 때의 폴더 경로 문자열

    Returns
    -------
    Path
        출력 폴더 경로
    """
    if output_mode == "custom" and custom_output:
        return Path(custom_output)
    return sbs_path.parent
