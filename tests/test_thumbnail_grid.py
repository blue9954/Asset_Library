"""보이는 카드만 만드는 그리드의 동작 테스트 (실제 위젯과 마우스 이벤트 사용)."""
from __future__ import annotations

import os
from dataclasses import replace
from datetime import datetime
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from core import favorites, tagger
from core.rater import get_rating
from core.scanner import SBSFileInfo
from ui.thumbnail_grid_panel import ThumbnailGridPanel

COUNT = 5000


def _infos(folder: Path, count: int) -> list[SBSFileInfo]:
    return [
        SBSFileInfo(folder / f"m{i:05d}.sbs", None, None, folder / "h", 1, datetime(2026, 1, 1))
        for i in range(count)
    ]


@pytest.fixture
def grid(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(QApplication, "doubleClickInterval", lambda *_: 20)
    monkeypatch.setattr(favorites, "_FAVORITES_FILE", tmp_path / "favorites.json")
    panel = ThumbnailGridPanel()
    panel.resize(980, 700)
    panel.show()
    panel.set_files(_infos(tmp_path, COUNT))
    app.processEvents()
    yield panel
    panel.close()
    panel.deleteLater()
    app.processEvents()


def _bar(grid):
    return grid._scroll.verticalScrollBar()


def _on_screen(grid) -> list[Path]:
    view = grid._scroll.viewport()
    return [p for p, c in grid._cards.items()
            if view.rect().intersects(c.rect().translated(c.mapTo(view, QPoint(0, 0))))]


def _wait_click(card):
    """더블클릭 판정 시간이 지나 클릭이 확정될 때까지 기다립니다."""
    for _ in range(300):
        QTest.qWait(10)
        if not card.has_pending_click:
            return
    pytest.fail("클릭이 확정되지 않음")


def _click(grid, path, modifier=Qt.KeyboardModifier.NoModifier):
    card = grid._cards[path]
    QTest.mouseClick(card._img_label, Qt.MouseButton.LeftButton, modifier)
    _wait_click(card)


def test_only_visible_cards_exist_and_every_file_is_reachable(grid):
    assert 0 < len(grid._cards) < 60
    assert grid._ordered_paths[0] in _on_screen(grid)
    seen = set()
    step = grid._scroll.viewport().height()
    for value in range(0, _bar(grid).maximum() + step, step):
        _bar(grid).setValue(value)
        seen.update(_on_screen(grid))
        assert len(grid._cards) < 60
    assert seen == set(grid._ordered_paths)


def test_cards_do_not_overlap_and_fill_the_viewport(grid):
    _bar(grid).setValue(_bar(grid).maximum() // 2 + 37)
    rects = [c.geometry() for c in grid._cards.values()]
    assert not any(a.intersects(b) for i, a in enumerate(rects) for b in rects[i + 1:])
    view = grid._scroll.viewport()
    tops = {c.mapTo(view, QPoint(0, 0)).y() for c in grid._cards.values()}
    assert min(tops) <= 8 and max(tops) + rects[0].height() + 8 >= view.height()


def test_check_survives_scrolling_away(grid):
    first = grid._ordered_paths[0]
    _click(grid, first)
    assert grid._cards[first].is_checked
    _bar(grid).setValue(_bar(grid).maximum())
    assert first not in grid._cards
    assert [i.sbs_path for i in grid.get_checked_infos()] == [first]
    _bar(grid).setValue(0)
    assert grid._cards[first].is_checked


def test_shift_click_selects_range_across_unseen_cards(grid):
    _click(grid, grid._ordered_paths[1])
    _bar(grid).setValue(_bar(grid).maximum())
    _click(grid, grid._ordered_paths[-2], Qt.KeyboardModifier.ShiftModifier)
    assert [i.sbs_path for i in grid.get_checked_infos()] == grid._ordered_paths[1:-1]
    assert grid._cards[grid._ordered_paths[-2]].is_checked
    grid.clear_checks()
    assert not grid.get_checked_infos() and not any(c.is_checked for c in grid._cards.values())


def test_scrolling_right_after_click_does_not_lose_it(grid):
    first = grid._ordered_paths[0]
    card = grid._cards[first]
    QTest.mouseClick(card._img_label, Qt.MouseButton.LeftButton)
    _bar(grid).setValue(_bar(grid).maximum())
    _wait_click(card)
    assert [i.sbs_path for i in grid.get_checked_infos()] == [first]


def test_clicking_empty_space_clears_checks(grid, tmp_path):
    grid.set_files(_infos(tmp_path, 2))
    _click(grid, grid._ordered_paths[0])
    assert grid.get_checked_infos()
    QTest.mouseClick(grid._container, Qt.MouseButton.LeftButton, pos=grid._container.rect().bottomRight() - QPoint(3, 3))
    assert not grid.get_checked_infos()


def test_rating_survives_scrolling_away(grid):
    first = grid._ordered_paths[0]
    received = []
    grid.rating_changed.connect(lambda info, stars: received.append((info.sbs_path, stars)))
    grid._cards[first]._star_widget._on_star_clicked(4)
    assert received == [(first, 4)] and get_rating(first) == 4
    _bar(grid).setValue(_bar(grid).maximum())
    _bar(grid).setValue(0)
    assert grid._cards[first]._star_widget.rating == 4


def test_context_menu_signals_work_on_recreated_cards(grid):
    last = grid._ordered_paths[-1]
    _bar(grid).setValue(_bar(grid).maximum())
    toggled, opened = [], []
    grid.favorite_toggled.connect(lambda info: toggled.append(info.sbs_path))

    def choose_favorite():
        menu = QApplication.activePopupWidget()
        opened.extend(a.text() for a in menu.actions())
        menu.setActiveAction(next(a for a in menu.actions() if "즐겨찾기" in a.text()))
        QTest.keyClick(menu, Qt.Key.Key_Return)

    card = grid._cards[last]
    QTimer.singleShot(50, choose_favorite)
    QTimer.singleShot(3000, lambda: (m := QApplication.activePopupWidget()) and m.close())   # 멈춤 방지
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(5, 5), card.mapToGlobal(QPoint(5, 5)))
    QApplication.sendEvent(card, event)
    assert opened and toggled == [last]


def test_refresh_of_offscreen_file_is_applied_when_shown(grid):
    last = grid._ordered_paths[-1]
    grid.refresh_card(replace(grid._infos[last], hash_changed=True))
    _bar(grid).setValue(_bar(grid).maximum())
    assert grid._cards[last].info.hash_changed


def test_resize_moves_cards_without_recreating_them(grid):
    first = grid._ordered_paths[0]
    card, cols = grid._cards[first], grid._cols
    _click(grid, first)
    grid.resize(600, 700)
    QApplication.processEvents()
    assert grid._cols < cols and grid._cards[first] is card and card.is_checked
    assert grid._scroll.horizontalScrollBar().maximum() == 0


def test_card_size_change_and_empty_list(grid):
    grid.set_card_size(96)
    assert all(c._card_size == 96 for c in grid._cards.values()) and grid._cards
    grid.set_files([])
    assert not grid._cards and grid._empty_label.isVisible() and _bar(grid).maximum() == 0


def test_tag_filter_with_map_does_not_touch_disk(tmp_path, monkeypatch):
    infos = _infos(tmp_path, 3)
    tag_map = {infos[0].sbs_path: ["#Rock", "#Wet"], infos[1].sbs_path: ["#Rock"], infos[2].sbs_path: []}
    monkeypatch.setattr(tagger, "ensure_tags", lambda _i: pytest.fail("디스크 접근"))
    assert tagger.collect_tag_counts(infos, tag_map) == {"#Rock": 2, "#Wet": 1}
    assert tagger.files_for_tags(frozenset({"#Rock", "#Wet"}), infos, tag_map) == infos[:1]


def test_load_tag_map_reads_saved_tags_without_creating_files(tmp_path):
    edited, plain, broken = (
        replace(i, sbs_path=tmp_path / f"{name}.sbs")
        for i, name in zip(_infos(tmp_path, 3), ("Edited", "RockWall", "Broken"))
    )
    tagger.save_tags(tagger.tags_path_for(edited), ["#Custom"])
    tagger.tags_path_for(broken).write_bytes(b"\xff\xfe\xff")
    tag_map = tagger.load_tag_map([edited, plain, broken])
    assert tag_map[edited.sbs_path] == ["#Custom"]
    assert tag_map[plain.sbs_path] == ["#Rock", "#Wall"]
    assert tag_map[broken.sbs_path] == ["#Broken"]
    assert not tagger.tags_path_for(plain).exists()
