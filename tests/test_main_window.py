"""MainWindow 통합 테스트 — offscreen Qt, 사용자 설정 파일과 격리."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PIL import Image
from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QApplication, QMessageBox

from core import config, favorites
from ui import main_window as mw
from ui.asset_modes import ALL_MODE, MODES, mode_for_path
from ui.progress_dialog import ProgressDialog


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    home = tmp_path / "home"
    monkeypatch.setattr(config, "_CONFIG_DIR", home)
    monkeypatch.setattr(config, "_CONFIG_FILE", home / "config.json")
    monkeypatch.setattr(config, "_cache", None)
    monkeypatch.setattr(favorites, "_load", lambda: set())
    monkeypatch.setattr(mw, "find_sd_paths", lambda _p: None)
    monkeypatch.setattr(mw, "find_sp_paths", lambda _p: None)
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    win = mw.MainWindow()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


@pytest.fixture
def assets(tmp_path):
    root = tmp_path / "assets"
    root.mkdir()
    for ext in ("sbs", "spp", "blend", "psd", "fbx", "hip"):
        (root / f"file_{ext}.{ext}").write_bytes(b"x")
    for name in ("one", "two"):
        Image.new("RGB", (32, 32), (90, 120, 30)).save(root / f"{name}.jpg")
    return root


@pytest.mark.parametrize("mode", list(MODES))
def test_each_mode_scans_its_own_type(window, assets, mode):
    window._on_type_search_requested(mode, assets)
    assert window._infos
    assert {i.file_type for i in window._infos} == {MODES[mode].file_type}
    assert window._mode == mode


def test_all_mode_scans_every_type(window, assets):
    window._on_all_search_requested(assets)
    assert {i.file_type for i in window._infos} == {m.file_type for m in MODES.values()}
    assert window._mode == ALL_MODE


def test_jpg_batch_end_to_end(window, assets):
    window._on_type_search_requested("JPG", assets)
    window._start_batch(assets)
    assert len(window._infos) == 2
    assert all(i.has_thumbnail and not i.hash_changed for i in window._infos)


def test_reset_selected_deletes_hash_and_thumbnail(window, assets):
    window._on_type_search_requested("JPG", assets)
    window._start_batch(assets)
    info = window._infos[0]
    window._last_clicked_info = info
    window._reset_hashes_toolbar()
    assert not info.hash_path.exists()
    assert not info.thumbnail_path.exists()
    assert window._infos[0].hash_changed
    assert window._infos[1].has_thumbnail


@pytest.mark.parametrize("trigger", ["button", "escape"])
def test_cancel_stops_remaining_files(window, assets, monkeypatch, trigger):
    from core import jpg_batch_runner

    window._on_type_search_requested("JPG", assets)

    def slow(jpg_path, output_path, size):
        import time
        time.sleep(0.4)
        return True

    monkeypatch.setattr(jpg_batch_runner, "generate_thumbnail", slow)
    runner = window._create_runner("JPG", window._infos, False)

    def cancel():
        dlg = window._progress
        dlg._cancel_btn.click() if trigger == "button" else dlg.reject()
        assert dlg.isVisible()   # 러너가 멈출 때까지 창 유지

    QTimer.singleShot(100, cancel)
    runner.batch_finished.connect(lambda _s: QTimer.singleShot(50, lambda: window._progress.accept()))
    summary = window._run_batch(runner, 2)
    assert (summary.success, summary.skipped) == (1, 1)


def test_dialog_closes_when_runner_dies_without_summary(window):
    dlg = ProgressDialog(1, window)
    QTimer.singleShot(0, dlg.on_runner_stopped)
    assert dlg.exec() == ProgressDialog.DialogCode.Accepted


def test_f5_is_bound_once(window):
    f5 = QKeySequence("F5")
    assert sum(a.shortcut() == f5 for a in window.findChildren(QAction)) == 1


def test_favorite_switches_to_matching_mode(window, assets):
    window._on_type_search_requested("SP", assets)
    window._on_favorite_file_requested(assets / "file_fbx.fbx")
    assert window._mode == "FBX"
    assert [i.stem for i in window._infos] == ["file_fbx"]


def test_mode_for_path(tmp_path):
    assert mode_for_path(tmp_path / "A.JPEG").key == "JPG"
    assert mode_for_path(tmp_path / "a.txt") is None
