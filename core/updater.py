"""
core/updater.py — sbsupdater.exe 래퍼

SBS 파일을 현재 SD 버전 형식으로 업그레이드합니다.

전략:
  1. 임시 디렉토리를 출력 경로로 지정
     → 입력과 출력이 같은 폴더일 때 sbsupdater 가 덮어쓰기를
       거부·무시하는 동작을 완전히 회피
  2. stdin 에 "y\n" 을 반복 전달
     → sbsupdater 가 "Update file version?" 을 물을 때 자동 수락
  3. 임시 디렉토리에서 .sbs 파일을 찾아 원본 위치로 복사
     → 파일명·구조가 달라도 rglob 로 안전하게 탐색
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from .writable import make_writable


class UpdaterError(RuntimeError):
    """sbsupdater 실행 실패 시 발생합니다."""


def upgrade_sbs(
    sbsupdater: Path,
    sbs_path: Path,
    sd_packages: Path | None = None,
    timeout: int = 120,
) -> None:
    """
    sbsupdater 로 SBS 파일을 업그레이드하고 원본을 덮어씁니다.

    Parameters
    ----------
    sbsupdater : Path
        sbsupdater.exe 경로
    sbs_path : Path
        업그레이드할 .sbs 파일 경로
    sd_packages : Path
        SD 내장 패키지 경로 (resources/packages)
    timeout : int
        타임아웃 (초)

    Raises
    ------
    UpdaterError
        실행 실패, 타임아웃, 또는 sbsupdater 오류 시
    """
    with tempfile.TemporaryDirectory() as tmp_dir:
        out_dir = Path(tmp_dir)

        cmd = [
            str(sbsupdater),
            "--inputs",      str(sbs_path),
            "--output-path", str(out_dir),   # 입력과 분리된 경로 → 충돌 없음
        ]
        # sbs:// 프로토콜 의존성 해석에 필요 (cells_1.sbs, hbao.sbs 등 SD 내장 패키지)
        if sd_packages is not None and Path(sd_packages).exists():
            cmd += ["--presets-path", str(sd_packages)]
        try:
            result = subprocess.run(
                cmd,
                input="y\n" * 30,    # "Update file version?" 프롬프트 자동 수락
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise UpdaterError(
                f"sbsupdater 타임아웃 ({timeout}s): {sbs_path.name}"
            ) from exc
        except OSError as exc:
            raise UpdaterError(f"sbsupdater 실행 실패: {exc}") from exc

        if result.returncode != 0:
            detail = (result.stderr or result.stdout).strip()
            raise UpdaterError(
                f"sbsupdater 오류 (code {result.returncode}): {detail}"
            )

        # 업그레이드된 파일을 원본 위치로 복사
        # 먼저 같은 파일명으로 직접 탐색, 없으면 임시 디렉토리 전체를 재귀 탐색
        upgraded = out_dir / sbs_path.name
        if not upgraded.exists():
            candidates = list(out_dir.rglob("*.sbs"))
            upgraded = candidates[0] if candidates else upgraded

        if upgraded.exists():
            make_writable(sbs_path)
            shutil.copy2(str(upgraded), str(sbs_path))
        # 출력 파일 없음 = 업그레이드 불필요 (이미 최신 포맷) → 원본 그대로 유지
