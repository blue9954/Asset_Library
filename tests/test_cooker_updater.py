"""
tests/test_cooker_updater.py — sbscooker / sbsupdater Mock 테스트
"""
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.cooker import CookerError, cook_to_sbsar, resolve_sbsar_output_dir
from core.updater import UpdaterError, upgrade_sbs


# ── cooker ────────────────────────────────────────

def test_cook_success(tmp_path):
    """sbscooker 성공 시 .sbsar 경로 반환."""
    sbsar_file = tmp_path / "Forest_Floor.sbsar"
    sbsar_file.write_bytes(b"fake")

    sbs_path = tmp_path / "Forest_Floor.sbs"
    sbs_path.write_text("<graph/>")

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stderr="", stdout="")
        result = cook_to_sbsar(
            sbscooker=Path("sbscooker.exe"),
            sbs_path=sbs_path,
            output_dir=tmp_path,
        )
    assert result == sbsar_file


def test_cook_nonzero_exit_raises(tmp_path):
    sbs = tmp_path / "Bad.sbs"
    sbs.write_text("<graph/>")
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=1, stderr="graph error", stdout="")
        with pytest.raises(CookerError, match="graph error"):
            cook_to_sbsar(Path("sbscooker.exe"), sbs, tmp_path)


def test_cook_no_sbsar_output_raises(tmp_path):
    sbs = tmp_path / "Empty.sbs"
    sbs.write_text("<graph/>")
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stderr="", stdout="")
        with pytest.raises(CookerError, match=".sbsar"):
            cook_to_sbsar(Path("sbscooker.exe"), sbs, tmp_path)


def test_cook_timeout_raises(tmp_path):
    sbs = tmp_path / "Slow.sbs"
    sbs.write_text("<graph/>")
    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 1)):
        with pytest.raises(CookerError, match="타임아웃"):
            cook_to_sbsar(Path("sbscooker.exe"), sbs, tmp_path)


def test_resolve_same_as_sbs(tmp_path):
    sbs = tmp_path / "sub" / "test.sbs"
    sbs.parent.mkdir()
    sbs.write_text("")
    out = resolve_sbsar_output_dir(sbs, "same_as_sbs", "")
    assert out == sbs.parent


def test_resolve_custom_output(tmp_path):
    sbs = tmp_path / "test.sbs"
    sbs.write_text("")
    custom = str(tmp_path / "export")
    out = resolve_sbsar_output_dir(sbs, "custom", custom)
    assert out == Path(custom)


# ── updater ───────────────────────────────────────

def test_upgrade_success(tmp_path):
    sbs = tmp_path / "Test.sbs"
    sbs.write_text("<graph/>")
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stderr="", stdout="")
        upgrade_sbs(Path("sbsupdater.exe"), sbs, tmp_path / "packages")
    mock_run.assert_called_once()
    cmd  = mock_run.call_args[0][0]
    kwargs = mock_run.call_args[1]
    assert "sbsupdater.exe" in cmd[0]
    assert "--inputs" in cmd
    assert "--output-path" in cmd
    assert "--quiet" not in cmd            # --quiet 제거됨
    assert "y\n" in (kwargs.get("input") or "")  # stdin 자동 수락 확인


def test_upgrade_timeout_raises(tmp_path):
    sbs = tmp_path / "Test.sbs"
    sbs.write_text("<graph/>")
    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 1)):
        with pytest.raises(UpdaterError, match="타임아웃"):
            upgrade_sbs(Path("sbsupdater.exe"), sbs, tmp_path)


def test_upgrade_nonzero_raises(tmp_path):
    sbs = tmp_path / "Test.sbs"
    sbs.write_text("<graph/>")
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=2, stderr="version error", stdout="")
        with pytest.raises(UpdaterError, match="version error"):
            upgrade_sbs(Path("sbsupdater.exe"), sbs, tmp_path)


def test_no_shell_injection():
    """shell=False 가 보장되는지 확인."""
    sbs_path = Path("/fake/Test ; rm -rf /.sbs")
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stderr="", stdout="")
        try:
            upgrade_sbs(Path("sbsupdater.exe"), sbs_path, Path("/fake/packages"))
        except Exception:
            pass
    if mock_run.called:
        kwargs = mock_run.call_args[1]
        assert kwargs.get("shell", False) is False
