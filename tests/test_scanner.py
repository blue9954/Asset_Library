"""tests/test_scanner.py"""
from pathlib import Path

import pytest

from core.scanner import scan_sbs_files, scan_sbsar_files, DEFAULT_EXCLUDE_DIRS


def test_scan_finds_sbs_files(tmp_workspace):
    results = scan_sbs_files(tmp_workspace)
    stems = [r.stem for r in results]
    assert "Forest_Floor" in stems
    assert "Rock" in stems
    assert len(results) == 2


def test_scan_metadata(tmp_workspace):
    results = scan_sbs_files(tmp_workspace)
    for r in results:
        assert r.file_size > 0
        assert r.modified_at is not None
        assert r.hash_path.name.endswith(".sha256")


def test_scan_excludes_autosave(tmp_workspace):
    autosave = tmp_workspace / ".autosave" / "Hidden.sbs"
    autosave.parent.mkdir()
    autosave.write_text("<graph/>")

    results = scan_sbs_files(tmp_workspace)
    stems = [r.stem for r in results]
    assert "Hidden" not in stems


def test_scan_no_sbsar_initially(tmp_workspace):
    results = scan_sbs_files(tmp_workspace)
    assert all(r.sbsar_path is None for r in results)


def test_scan_detects_existing_sbsar(tmp_workspace):
    sbsar = tmp_workspace / "027_Forest_Floor" / "Forest_Floor.sbsar"
    sbsar.write_bytes(b"fake_sbsar")

    results = scan_sbs_files(tmp_workspace)
    ff = next(r for r in results if r.stem == "Forest_Floor")
    assert ff.sbsar_path == sbsar
    assert ff.has_sbsar


def test_scan_detects_thumbnail(tmp_workspace):
    from PIL import Image
    import numpy as np
    thumb = tmp_workspace / "027_Forest_Floor" / "Forest_Floor_preview.png"
    Image.fromarray(np.zeros((64, 64, 3), dtype="uint8")).save(str(thumb))

    results = scan_sbs_files(tmp_workspace)
    ff = next(r for r in results if r.stem == "Forest_Floor")
    assert ff.has_thumbnail


def test_scan_sbsar_files(tmp_workspace):
    (tmp_workspace / "027_Forest_Floor" / "Forest_Floor.sbsar").write_bytes(b"x")
    results = scan_sbsar_files(tmp_workspace)
    assert len(results) == 1
