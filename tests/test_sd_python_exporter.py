"""
tests/test_sd_python_exporter.py — core/sd_python_exporter 단위 테스트
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.sd_python_exporter import export_via_sd, _SCRIPT_PATH, _find_sd_python


# ──────────────────────────────────────────────────
# _SCRIPT_PATH 존재 확인
# ──────────────────────────────────────────────────
def test_script_path_exists():
    assert _SCRIPT_PATH.exists(), f"sd_export_textures.py 없음: {_SCRIPT_PATH}"


# ──────────────────────────────────────────────────
# _find_sd_python: Python 탐색 테스트
# ──────────────────────────────────────────────────
def test_find_sd_python_finds_bundled_python(tmp_path):
    fake_sd = tmp_path / "sd.exe"
    fake_sd.touch()
    py_dir = tmp_path / "Python"
    py_dir.mkdir()
    py_exe = py_dir / "python.exe"
    py_exe.touch()

    result = _find_sd_python(fake_sd)
    assert result == py_exe


def test_find_sd_python_returns_none_when_missing(tmp_path):
    fake_sd = tmp_path / "sd.exe"
    fake_sd.touch()
    assert _find_sd_python(fake_sd) is None


# ──────────────────────────────────────────────────
# sd_app 번들 Python 없으면 빈 리스트
# ──────────────────────────────────────────────────
def test_export_via_sd_returns_empty_when_no_python(tmp_path):
    fake_sd = tmp_path / "sd.exe"
    fake_sd.touch()
    fake_sbs = tmp_path / "mat.sbs"
    fake_sbs.touch()
    # Python 서브디렉터리 없음 → _find_sd_python returns None
    result = export_via_sd(
        sd_app=fake_sd,
        sbs_path=fake_sbs,
        output_dir=tmp_path / "Textures",
    )
    assert result == []


# ──────────────────────────────────────────────────
# subprocess 성공 → JSON에서 exported 경로 반환
# ──────────────────────────────────────────────────
def test_export_via_sd_returns_exported_paths(tmp_path):
    fake_sd = tmp_path / "sd.exe"
    fake_sd.touch()
    # 번들 Python 설정
    py_dir = tmp_path / "Python"
    py_dir.mkdir()
    (py_dir / "python.exe").touch()

    fake_sbs = tmp_path / "mat.sbs"
    fake_sbs.touch()

    out_dir = tmp_path / "Textures"
    out_dir.mkdir()

    bc = out_dir / "mat_BaseColor.png"
    bc.touch()

    def fake_run(cmd, **kwargs):
        result_json = Path(cmd[-1])
        result_json.write_text(
            json.dumps({"exported": [str(bc)]}),
            encoding="utf-8",
        )
        return MagicMock(returncode=0)

    with patch("core.sd_python_exporter.subprocess.run", side_effect=fake_run):
        result = export_via_sd(
            sd_app=fake_sd,
            sbs_path=fake_sbs,
            output_dir=out_dir,
        )

    assert len(result) == 1
    assert result[0] == bc


# ──────────────────────────────────────────────────
# subprocess TimeoutExpired → 빈 리스트
# ──────────────────────────────────────────────────
def _make_sd_with_python(tmp_path: Path) -> Path:
    """테스트용 SD 설치 폴더 구조(sd.exe + Python/python.exe) 생성."""
    fake_sd = tmp_path / "sd.exe"
    fake_sd.touch()
    py_dir = tmp_path / "Python"
    py_dir.mkdir()
    (py_dir / "python.exe").touch()
    return fake_sd


def test_export_via_sd_timeout_returns_empty(tmp_path):
    fake_sd = _make_sd_with_python(tmp_path)
    fake_sbs = tmp_path / "mat.sbs"
    fake_sbs.touch()

    with patch(
        "core.sd_python_exporter.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd="python", timeout=1),
    ):
        result = export_via_sd(
            sd_app=fake_sd,
            sbs_path=fake_sbs,
            output_dir=tmp_path / "Textures",
            timeout=1,
        )

    assert result == []


# ──────────────────────────────────────────────────
# subprocess가 결과 JSON을 작성하지 않으면 빈 리스트
# ──────────────────────────────────────────────────
def test_export_via_sd_no_json_returns_empty(tmp_path):
    fake_sd = _make_sd_with_python(tmp_path)
    fake_sbs = tmp_path / "mat.sbs"
    fake_sbs.touch()

    def fake_run(cmd, **kwargs):
        result_json = Path(cmd[-1])
        result_json.unlink(missing_ok=True)
        return MagicMock(returncode=1)

    with patch("core.sd_python_exporter.subprocess.run", side_effect=fake_run):
        result = export_via_sd(
            sd_app=fake_sd,
            sbs_path=fake_sbs,
            output_dir=tmp_path / "Textures",
        )

    assert result == []


# ──────────────────────────────────────────────────
# exported 경로 중 실제로 존재하지 않는 파일은 제외
# ──────────────────────────────────────────────────
def test_export_via_sd_filters_missing_files(tmp_path):
    fake_sd = _make_sd_with_python(tmp_path)
    fake_sbs = tmp_path / "mat.sbs"
    fake_sbs.touch()

    def fake_run(cmd, **kwargs):
        result_json = Path(cmd[-1])
        result_json.write_text(
            json.dumps({"exported": [str(tmp_path / "ghost.png")]}),
            encoding="utf-8",
        )
        return MagicMock(returncode=0)

    with patch("core.sd_python_exporter.subprocess.run", side_effect=fake_run):
        result = export_via_sd(
            sd_app=fake_sd,
            sbs_path=fake_sbs,
            output_dir=tmp_path / "Textures",
        )

    assert result == []


# ──────────────────────────────────────────────────
# 커맨드 구성: python.exe script.py -- 인자 확인
# ──────────────────────────────────────────────────
def test_export_via_sd_command_structure(tmp_path):
    fake_sd = _make_sd_with_python(tmp_path)
    fake_sbs = tmp_path / "my_material.sbs"
    fake_sbs.touch()
    out_dir = tmp_path / "Textures"

    captured_cmd: list[str] = []

    def fake_run(cmd, **kwargs):
        captured_cmd.extend(cmd)
        result_json = Path(cmd[-1])
        result_json.write_text(json.dumps({"exported": []}), encoding="utf-8")
        return MagicMock(returncode=0)

    with patch("core.sd_python_exporter.subprocess.run", side_effect=fake_run):
        export_via_sd(sd_app=fake_sd, sbs_path=fake_sbs, output_dir=out_dir)

    # cmd[0] = python.exe, cmd[1] = script.py, cmd[2] = "--", cmd[3..] = positional
    python_exe = str(tmp_path / "Python" / "python.exe")
    assert captured_cmd[0] == python_exe
    assert captured_cmd[1] == str(_SCRIPT_PATH)
    assert "--" in captured_cmd
    sep_idx = captured_cmd.index("--")
    positional = captured_cmd[sep_idx + 1:]
    assert positional[0] == str(fake_sbs)    # sbs_path
    assert positional[1] == str(out_dir)      # output_dir
    assert positional[2] == "my_material"     # stem
    assert positional[3] == "512"             # resolution default
