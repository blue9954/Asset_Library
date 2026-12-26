"""읽기 전용 파일 처리 — 검색은 속성을 바꾸지 않고, 쓰거나 지울 파일만 직전에 해제한다."""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from core import cooker, renderer, updater
from core.config import AppConfig
from core.hasher import delete_hash, delete_hashes_in_folder, delete_sp_previews_in_folder, save_hash
from core.jpg_batch_runner import JPGThumbnailWorker
from core.rater import get_rating, set_rating
from core.sidecar import hash_path_for, preview_path_for, stars_path_for
from core.writable import retry_writable
from ui.asset_modes import MODES


def _locked(path: Path, data: bytes = b"old") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(stat.S_IREAD)
    return path


def _is_locked(path: Path) -> bool:
    return not path.stat().st_mode & stat.S_IWRITE


@pytest.fixture(autouse=True)
def unlock_after(tmp_path):
    yield
    for path in tmp_path.rglob("*"):
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


def test_search_does_not_change_attributes_or_run_commands(tmp_path, monkeypatch):
    files = [_locked(tmp_path / n) for n in ("a.sbs", "dependencies/b.sbs", "note.txt")]
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("외부 명령 실행"))
    assert [i.stem for i in MODES["SD"].scan(tmp_path, AppConfig(), None)] == ["a"]
    assert all(_is_locked(f) for f in files)


def test_upgrade_overwrites_only_the_target(tmp_path, monkeypatch):
    target, other = _locked(tmp_path / "a.sbs"), _locked(tmp_path / "b.sbs")

    def fake_run(cmd, **_):
        (Path(cmd[cmd.index("--output-path") + 1]) / "a.sbs").write_bytes(b"new")
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(updater.subprocess, "run", fake_run)
    updater.upgrade_sbs(Path("sbsupdater"), target)
    assert target.read_bytes() == b"new" and _is_locked(other)


def test_cook_and_texture_export_can_overwrite(tmp_path, monkeypatch):
    _locked(tmp_path / "a.sbsar")
    texture = _locked(tmp_path / "Textures" / "a_basecolor.png")

    def fake_cook(cmd, **_):
        (tmp_path / "a.sbsar").write_bytes(b"new")
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(cooker.subprocess, "run", fake_cook)
    sbsar = cooker.cook_to_sbsar(Path("sbscooker"), tmp_path / "a.sbs", tmp_path)
    assert sbsar.read_bytes() == b"new"

    def fake_render(_exe, _sbsar, out, *_):
        Image.effect_noise((64, 64), 80).convert("RGB").save(out / texture.name)
        return SimpleNamespace(returncode=0, stdout="", stderr="")
    monkeypatch.setattr(renderer, "_run_render", fake_render)
    assert renderer.export_all_textures(Path("sbsrender"), sbsar, texture.parent, 64) == [texture]


def test_thumbnail_hash_and_rating_can_overwrite(tmp_path):
    source = tmp_path / "a.jpg"
    Image.new("RGB", (32, 32), (200, 0, 0)).save(source)
    source.chmod(stat.S_IREAD)
    for path in (preview_path_for(source), hash_path_for(source), stars_path_for(source)):
        _locked(path)
    infos = [replace(i, hash_changed=True) for i in MODES["JPG"].scan(tmp_path, AppConfig(), None)]
    JPGThumbnailWorker(infos, AppConfig()).run()
    with Image.open(preview_path_for(source)) as img:
        assert img.size == (512, 512)
    assert hash_path_for(source).read_bytes() != b"old"
    set_rating(source, 4)
    assert get_rating(source) == 4
    assert _is_locked(source)   # 원본은 쓰지 않으므로 그대로


def test_locked_files_can_be_deleted(tmp_path):
    source = tmp_path / "a.jpg"
    source.write_bytes(b"x")
    info = MODES["JPG"].scan(tmp_path, AppConfig(), None)[0]
    save_hash(info)
    info.hash_path.chmod(stat.S_IREAD)
    delete_hash(info)
    _locked(hash_path_for(source)), _locked(preview_path_for(source)), _locked(stars_path_for(source))
    assert delete_hashes_in_folder(tmp_path) == 1 and delete_sp_previews_in_folder(tmp_path) == 1
    set_rating(source, 0)
    assert not any((tmp_path / "thumbnail").iterdir())

    _locked(tmp_path / "Textures" / "t.png")
    shutil.rmtree(tmp_path / "Textures", onexc=retry_writable)
    assert not (tmp_path / "Textures").exists()


def test_locked_legacy_sidecars_are_migrated(tmp_path):
    (tmp_path / "a.sbs").write_bytes(b"x")
    old = [_locked(tmp_path / "thumbnail" / n, d) for n, d in (("a.stars", b"3"), ("a_preview.png", b"img"))]
    info = MODES["SD"].scan(tmp_path, AppConfig(), None)[0]
    assert info.rating == 3 and info.has_thumbnail and not any(p.exists() for p in old)
