"""tests/test_report.py"""
import json
from pathlib import Path
from datetime import datetime

import pytest

from core.batch_runner import BatchSummary, FileResult, FileStatus
from core.scanner import SBSFileInfo
from utils.report import save_failed_txt, save_report_json


def _make_info(tmp_path: Path, name: str) -> SBSFileInfo:
    sbs = tmp_path / name
    sbs.write_text("<graph/>")
    return SBSFileInfo(
        sbs_path       = sbs,
        sbsar_path     = None,
        thumbnail_path = None,
        hash_path      = tmp_path / (name + ".sha256"),
        file_size      = sbs.stat().st_size,
        modified_at    = datetime.now(),
    )


def _make_summary(tmp_path: Path) -> BatchSummary:
    info_ok  = _make_info(tmp_path, "Good.sbs")
    info_bad = _make_info(tmp_path, "Bad.sbs")

    s = BatchSummary(total=2, success=1, failed=1, elapsed_seconds=10.0)
    s.results = [
        FileResult(info=info_ok,  status=FileStatus.SUCCESS),
        FileResult(info=info_bad, status=FileStatus.FAILED_COOK, error_msg="graph error"),
    ]
    return s


def test_save_failed_txt(tmp_path):
    s = _make_summary(tmp_path)
    txt = save_failed_txt(s, tmp_path)
    assert txt is not None
    assert txt.exists()
    content = txt.read_text(encoding="utf-8")
    assert "COOK_ERROR" in content
    assert "graph error" in content
    assert "성공:    1개" in content
    assert "실패:    1개" in content


def test_save_failed_txt_no_failures(tmp_path):
    s = BatchSummary(total=1, success=1)
    s.results = [
        FileResult(info=_make_info(tmp_path, "Good.sbs"), status=FileStatus.SUCCESS)
    ]
    result = save_failed_txt(s, tmp_path)
    assert result is None


def test_save_report_json(tmp_path):
    s = _make_summary(tmp_path)
    json_path = save_report_json(s, tmp_path)
    assert json_path.exists()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["summary"]["total"] == 2
    assert data["summary"]["success"] == 1
    assert len(data["files"]) == 2


def test_report_json_structure(tmp_path):
    s = _make_summary(tmp_path)
    json_path = save_report_json(s, tmp_path)
    data = json.loads(json_path.read_text())
    assert "generated_at" in data
    assert "workspace" in data
    assert "summary" in data
    assert "files" in data
    file0 = data["files"][0]
    assert "path" in file0
    assert "status" in file0
    assert "elapsed_ms" in file0
