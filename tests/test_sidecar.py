"""부속 파일 이름 규칙과 이전 이름 마이그레이션 테스트."""
from __future__ import annotations

import os
import shutil

import pytest
from PIL import Image

from core.hasher import check_changed, compute_hash
from core.jpg_scanner import scan_jpg_files
from core.psd_scanner import scan_psd_files
from core.rater import get_rating, set_rating
from core.sidecar import (
    ASSET_EXTENSIONS, hash_path_for, migrate_legacy_sidecars, preview_path_for,
    stars_path_for, tags_path_for,
)
from core.sp_scanner import scan_spp_files


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "thumbnail").mkdir()
    return tmp_path


def _source(folder, name):
    path = folder / name
    path.write_bytes(name.encode())
    return path


def _legacy(folder, name, text="old"):
    path = folder / "thumbnail" / name
    path.write_text(text, encoding="utf-8")
    return path


def _legacy_hash(folder, stem, owner):
    return _legacy(folder, f"{stem}.sha256", f"{compute_hash(owner)}  {owner.name}  2026-01-01T00:00:00\n")


def test_same_stem_files_never_share_sidecars(folder):
    sources = [folder / f"a{ext}" for ext in ASSET_EXTENSIONS]
    for fn in (preview_path_for, hash_path_for, stars_path_for, tags_path_for):
        assert len({fn(s) for s in sources}) == len(sources)


def test_asset_extensions_match_registered_modes():
    from ui.asset_modes import MODES
    assert set(ASSET_EXTENSIONS) == {e for m in MODES.values() for e in m.extensions}


def test_single_file_keeps_everything_and_stays_unchanged(folder):
    src = _source(folder, "my rock  v2.jpg")
    for suffix, text in (("_preview.png", "img"), (".stars", "4"), (".tags", "#Custom")):
        _legacy(folder, f"my rock  v2{suffix}", text)
    old_hash = _legacy_hash(folder, "my rock  v2", src)
    os.utime(old_hash, (1_000_000_000, 1_000_000_000))

    info = scan_jpg_files(folder)[0]
    assert info.thumbnail_path == preview_path_for(src)
    assert info.thumbnail_path.read_text() == "img"
    assert info.rating == 4
    assert tags_path_for(src).read_text() == "#Custom"
    assert info.hash_path.stat().st_mtime == 1_000_000_000
    assert not check_changed(info)
    assert len(list((folder / "thumbnail").iterdir())) == 4   # 이전 이름은 남지 않음


def test_shared_preview_goes_to_file_recorded_in_hash(folder):
    psd, jpg = _source(folder, "a.psd"), _source(folder, "a.jpg")
    _legacy(folder, "a_preview.png")
    _legacy_hash(folder, "a", jpg)
    _legacy(folder, "a.stars", "3")

    psd_info = scan_psd_files(folder)[0]   # 소유자가 아닌 형식을 먼저 스캔해도 동일
    jpg_info = scan_jpg_files(folder)[0]
    assert not psd_info.has_thumbnail and check_changed(psd_info)
    assert jpg_info.has_thumbnail and not check_changed(jpg_info)
    assert (get_rating(psd), get_rating(jpg)) == (3, 3)

    set_rating(psd, 0)   # 이후에는 서로 독립적이며 이전 값이 되살아나지 않음
    assert (scan_psd_files(folder)[0].rating, scan_jpg_files(folder)[0].rating) == (0, 3)


def test_unknown_owner_copies_preview_and_marks_changed(folder):
    _source(folder, "a.psd"), _source(folder, "a.jpg")
    _legacy(folder, "a_preview.png")
    _legacy(folder, "a.sha256", "abc  deleted.fbx  2026-01-01T00:00:00")
    for info in scan_psd_files(folder) + scan_jpg_files(folder):
        assert info.has_thumbnail and check_changed(info)


def test_existing_new_files_are_not_overwritten(folder):
    src = _source(folder, "a.jpg")
    _legacy(folder, "a_preview.png", "old")
    _legacy(folder, "a.jpg_preview.png", "new")
    migrate_legacy_sidecars(src)
    assert preview_path_for(src).read_text() == "new"


def test_failed_copy_keeps_legacy_file(folder, monkeypatch):
    src = _source(folder, "a.jpg")
    old = _legacy(folder, "a.stars", "5")

    def fail(*_):
        raise PermissionError
    monkeypatch.setattr(shutil, "copy2", fail)
    migrate_legacy_sidecars(src)
    assert old.read_text() == "5"


def test_double_extension_does_not_steal_sidecars(folder):
    psd, _ = _source(folder, "a.psd"), _source(folder, "a.psd.jpg")
    preview_path_for(psd).write_text("psd")
    assert not scan_jpg_files(folder)[0].has_thumbnail
    assert preview_path_for(psd).read_text() == "psd"


def test_spp_leaves_preview_of_sbsar_alone(folder):
    _source(folder, "a.spp"), _source(folder, "a.sbsar")
    old = _legacy(folder, "a_preview.png")
    assert not scan_spp_files(folder)[0].has_thumbnail
    assert old.exists()


def test_same_stem_batches_do_not_overwrite_each_other(folder):
    from core.config import AppConfig
    from core.jpg_batch_runner import JPGThumbnailWorker
    from core.psd_batch_runner import PSDThumbnailWorker

    Image.new("RGB", (64, 64), (200, 0, 0)).save(folder / "a.jpg", quality=95)
    Image.new("RGB", (64, 64), (0, 0, 200)).save(folder / "tmp.png")
    (folder / "tmp.png").rename(folder / "a.psd")   # Pillow 폴백으로 열림

    PSDThumbnailWorker(scan_psd_files(folder), AppConfig()).run()
    JPGThumbnailWorker(scan_jpg_files(folder), AppConfig()).run()
    with Image.open(preview_path_for(folder / "a.psd")) as p, Image.open(preview_path_for(folder / "a.jpg")) as j:
        assert p.getpixel((256, 256))[2] > 150
        assert j.getpixel((256, 256))[0] > 150
    assert not any(check_changed(i) for i in scan_psd_files(folder) + scan_jpg_files(folder))
