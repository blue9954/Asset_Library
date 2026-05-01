"""tests/test_hasher.py"""
import pytest

from core.hasher import (
    check_changed, compute_hash, delete_hash, save_hash,
    update_changed_flags,
)


def test_compute_hash_deterministic(tmp_workspace):
    sbs = tmp_workspace / "027_Forest_Floor" / "Forest_Floor.sbs"
    h1 = compute_hash(sbs)
    h2 = compute_hash(sbs)
    assert h1 == h2
    assert len(h1) == 64   # SHA-256 hex


def test_new_file_is_changed(sbs_info):
    """해시 파일이 없으면 changed = True."""
    assert not sbs_info.hash_path.exists()
    assert check_changed(sbs_info) is True


def test_save_then_no_change(sbs_info):
    save_hash(sbs_info)
    assert sbs_info.hash_path.exists()
    assert check_changed(sbs_info) is False


def test_modified_file_is_changed(sbs_info):
    save_hash(sbs_info)
    sbs_info.sbs_path.write_text("<graph>MODIFIED</graph>", encoding="utf-8")
    assert check_changed(sbs_info) is True


def test_delete_hash_removes_file(sbs_info):
    save_hash(sbs_info)
    delete_hash(sbs_info)
    assert not sbs_info.hash_path.exists()


def test_update_changed_flags(tmp_workspace):
    from core.scanner import scan_sbs_files
    infos = scan_sbs_files(tmp_workspace)
    updated = update_changed_flags(infos)
    assert all(i.hash_changed for i in updated)  # 모두 신규


def test_hash_file_format(sbs_info):
    save_hash(sbs_info)
    text = sbs_info.hash_path.read_text(encoding="utf-8").strip()
    parts = text.split()
    assert len(parts) == 3       # hex  filename  timestamp
    assert len(parts[0]) == 64   # SHA-256
    assert parts[1].endswith(".sbs")
