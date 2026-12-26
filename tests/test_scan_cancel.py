"""검색 취소 테스트 — 모든 단계에서 멈추고, 취소 후 앱 상태가 그대로여야 한다."""
from __future__ import annotations

import os
import sys
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from core.cancellation import OperationCancelled, cancellable, check_cancelled
from core.config import AppConfig
from core.hasher import compute_hash, update_changed_flags
from core.tagger import load_tag_map
from tests.test_main_window import assets, window  # noqa: F401  (픽스처)
from ui import scan_worker
from ui.asset_modes import ALL_MODE, MODES
from ui.scan_dialog import ScanDialog
from utils import file_ops


# ── 취소 도구 ─────────────────────────────────────────────────────────────────
def test_check_does_nothing_outside_cancellable_or_in_other_threads():
    check_cancelled()
    errors = []

    def other():
        try:
            check_cancelled()
        except OperationCancelled as e:
            errors.append(e)
    with cancellable(lambda: True):
        thread = threading.Thread(target=other)
        thread.start()
        thread.join()
        with pytest.raises(OperationCancelled):
            check_cancelled()
    check_cancelled()
    assert not errors


@pytest.mark.parametrize("mode", list(MODES))
def test_enumeration_stops_even_without_matching_files(tmp_path, mode):
    for i in range(20):
        (tmp_path / f"{i}.txt").touch()
    calls = []
    with pytest.raises(OperationCancelled), cancellable(lambda: calls.append(1) or len(calls) > 3):
        MODES[mode].scan(tmp_path, AppConfig(), lambda *_: None)
    assert len(calls) == 4


@pytest.mark.parametrize("mode", list(MODES))
def test_scan_stops_between_files(tmp_path, mode):
    for i in range(30):
        (tmp_path / f"a{i}{MODES[mode].extensions[0]}").write_bytes(b"x")
    found = []
    with pytest.raises(OperationCancelled), cancellable(lambda: len(found) >= 3):
        MODES[mode].scan(tmp_path, AppConfig(), lambda count, _name: found.append(count))
    assert len(found) == 3


def test_hash_and_tag_phases_stop(tmp_path):
    big = tmp_path / "big.jpg"
    big.write_bytes(b"x" * 1_000_000)
    infos = MODES["JPG"].scan(tmp_path, AppConfig(), None)
    for step in (lambda: compute_hash(big), lambda: update_changed_flags(infos), lambda: load_tag_map(infos)):
        with pytest.raises(OperationCancelled), cancellable(lambda: True):
            step()


def test_external_command_is_killed():
    started = time.monotonic()
    with pytest.raises(OperationCancelled), cancellable(lambda: True):
        file_ops._run_cancellable([sys.executable, "-c", "import time; time.sleep(30)"])
    assert time.monotonic() - started < 5


# ── 다이얼로그 ────────────────────────────────────────────────────────────────
def _never_ends(_infos, _progress=None):
    """load_tag_map 대체 — 취소할 때까지 끝나지 않는 단계."""
    for _ in range(1000):
        check_cancelled()
        time.sleep(0.01)
    raise AssertionError("취소되지 않음")


def _cancel_soon(how):
    def act():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, ScanDialog)
        if how == "button":
            button = next(b for b in dialog.findChildren(QPushButton) if b.text() == "취소")
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        else:
            QTest.keyClick(dialog, Qt.Key.Key_Escape)
        assert dialog.isVisible()   # 스캔이 실제로 멈출 때까지 창을 유지
    QTimer.singleShot(150, act)


@pytest.mark.parametrize("how", ["button", "esc"])
def test_cancel_keeps_previous_results(window, assets, tmp_path, monkeypatch, how):  # noqa: F811
    window._on_type_search_requested("JPG", assets)
    before = window._infos, window._tag_map, window._mode, window._current_root, window._workspace
    cards  = list(window._grid._infos)

    with monkeypatch.context() as m:
        m.setattr(scan_worker, "load_tag_map", _never_ends)
        _cancel_soon(how)
        window._on_type_search_requested("PSD", tmp_path)

    after = window._infos, window._tag_map, window._mode, window._current_root, window._workspace
    assert after == before and list(window._grid._infos) == cards
    assert "취소" in window._status_label.text()
    window._on_type_search_requested("PSD", assets)   # 취소 후 다시 검색할 수 있음
    assert len(window._infos) == 1 and window._mode == "PSD"


def test_cancel_stops_remaining_types_in_all_mode(window, assets, monkeypatch):  # noqa: F811
    scanned = []
    original = ScanDialog.__init__

    def record(self, root, mode, *args):
        scanned.append(mode)
        original(self, root, mode, *args)
    monkeypatch.setattr(ScanDialog, "__init__", record)
    monkeypatch.setattr(scan_worker, "load_tag_map", _never_ends)
    _cancel_soon("button")
    window._on_all_search_requested(assets)
    assert scanned == [next(iter(MODES))]
    assert window._mode != ALL_MODE


def test_cancelled_search_does_not_start_thumbnail_batch(window, assets, monkeypatch):  # noqa: F811
    window._on_type_search_requested("JPG", assets)
    started = []
    monkeypatch.setattr(window, "_create_runner", lambda *a, **k: started.append(a))
    monkeypatch.setattr(scan_worker, "load_tag_map", _never_ends)
    _cancel_soon("button")
    window._start_mode_batch("JPG", assets)
    assert not started
