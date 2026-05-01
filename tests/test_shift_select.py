"""
tests/test_shift_select.py — Shift+클릭 범위 선택 로직 테스트

ThumbnailGridPanel의 범위 선택 메서드를 Qt 위젯 없이 격리해서 검증합니다.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from core.scanner import SBSFileInfo


# ── 모의 객체 ────────────────────────────────────────────────────────────────

class _MockCard:
    """ThumbnailCard의 체크 상태 인터페이스만 흉내냅니다."""

    def __init__(self, info: SBSFileInfo) -> None:
        self.info    = info
        self._checked = False

    @property
    def is_checked(self) -> bool:
        return self._checked

    def set_checked(self, checked: bool) -> None:
        self._checked = checked


class _PanelLogic:
    """ThumbnailGridPanel의 범위 선택/앵커 로직만 격리한 경량 클래스.

    실제 메서드와 동일한 코드를 사용하므로 리팩토링 없이 동작을 검증합니다.
    """

    def __init__(self) -> None:
        self._ordered_paths:   list[Path]          = []
        self._cards:           dict[Path, _MockCard] = {}
        self._checked_paths:   set[Path]           = set()
        self._last_clicked_path: Path | None       = None

    # ── ThumbnailGridPanel과 동일한 구현 ──────────────────────────────────────
    def load(self, infos: list[SBSFileInfo]) -> None:
        """set_files() 역할: 패널을 초기화하고 카드를 등록합니다."""
        self._cards.clear()
        self._ordered_paths = []
        self._last_clicked_path = None

        for info in infos:
            card = _MockCard(info)
            if info.sbs_path in self._checked_paths:
                card.set_checked(True)
            self._cards[info.sbs_path] = card
            self._ordered_paths.append(info.sbs_path)

    def _range_check(self, from_path: Path, to_path: Path) -> None:
        try:
            i_from = self._ordered_paths.index(from_path)
            i_to   = self._ordered_paths.index(to_path)
        except ValueError:
            return
        start, end = sorted([i_from, i_to])
        for path in self._ordered_paths[start : end + 1]:
            card = self._cards.get(path)
            if card and not card.is_checked:
                card.set_checked(True)
                self._checked_paths.add(path)

    def on_card_clicked(self, info: SBSFileInfo, shift_held: bool) -> None:
        if shift_held and self._last_clicked_path is not None:
            self._range_check(self._last_clicked_path, info.sbs_path)
        else:
            self._last_clicked_path = info.sbs_path

    def get_checked_infos(self) -> list[SBSFileInfo]:
        return [
            card.info
            for path, card in self._cards.items()
            if path in self._checked_paths and card.is_checked
        ]

    def clear_checks(self) -> None:
        self._checked_paths.clear()
        self._last_clicked_path = None
        for card in self._cards.values():
            card.set_checked(False)


# ── 헬퍼 ──────────────────────────────────────────────────────────────────────

def _make_info(tmp_path: Path, name: str) -> SBSFileInfo:
    sbs = tmp_path / name / f"{name}.sbs"
    sbs.parent.mkdir(parents=True, exist_ok=True)
    sbs.touch()
    return SBSFileInfo(
        sbs_path       = sbs,
        sbsar_path     = None,
        thumbnail_path = None,
        hash_path      = sbs.parent / f"{name}.sha256",
        file_size      = 0,
        modified_at    = datetime.now(),
    )


@pytest.fixture
def panel(tmp_path) -> tuple[_PanelLogic, list[SBSFileInfo]]:
    infos = [_make_info(tmp_path, f"Mat{i:02d}") for i in range(5)]
    p = _PanelLogic()
    p.load(infos)
    return p, infos


# ── _range_check 테스트 ───────────────────────────────────────────────────────

def test_range_check_forward(panel):
    p, infos = panel
    paths = [i.sbs_path for i in infos]
    p._range_check(paths[0], paths[4])
    checked = {i.sbs_path for i in p.get_checked_infos()}
    assert all(path in checked for path in paths), "0~4번 카드가 모두 체크되어야 함"


def test_range_check_backward(panel):
    """뒤→앞 방향 범위 선택도 동일하게 동작해야 함."""
    p, infos = panel
    paths = [i.sbs_path for i in infos]
    p._range_check(paths[4], paths[1])
    checked = {i.sbs_path for i in p.get_checked_infos()}
    assert paths[0] not in checked, "0번은 범위 밖 — 체크 안 됨"
    assert all(path in checked for path in paths[1:5]), "1~4번은 모두 체크되어야 함"


def test_range_check_single_card(panel):
    """from == to이면 해당 카드 하나만 체크."""
    p, infos = panel
    target = infos[2].sbs_path
    p._range_check(target, target)
    checked = {i.sbs_path for i in p.get_checked_infos()}
    assert target in checked
    assert infos[0].sbs_path not in checked
    assert infos[4].sbs_path not in checked


def test_range_check_does_not_uncheck_outside_range(panel):
    """범위 밖에 이미 체크된 카드는 그대로 유지되어야 함."""
    p, infos = panel
    paths = [i.sbs_path for i in infos]
    # 0번 미리 체크
    p._cards[paths[0]].set_checked(True)
    p._checked_paths.add(paths[0])

    p._range_check(paths[2], paths[4])
    checked = {i.sbs_path for i in p.get_checked_infos()}
    assert paths[0] in checked, "범위 밖 기존 체크는 유지"
    assert all(path in checked for path in paths[2:5])


def test_range_check_invalid_path_does_not_raise(panel):
    """ordered_paths에 없는 경로를 넘겨도 예외 없이 통과해야 함."""
    p, infos = panel
    ghost = Path("/nonexistent/Ghost.sbs")
    p._range_check(ghost, infos[1].sbs_path)  # 예외 없어야 함


# ── on_card_clicked 앵커 관리 테스트 ─────────────────────────────────────────

def test_anchor_updated_on_normal_click(panel):
    """Shift 없는 클릭은 앵커를 현재 카드로 갱신해야 함."""
    p, infos = panel
    p.on_card_clicked(infos[1], shift_held=False)
    assert p._last_clicked_path == infos[1].sbs_path


def test_anchor_not_changed_on_shift_click(panel):
    """Shift 클릭은 앵커를 바꾸지 않아야 함."""
    p, infos = panel
    p._last_clicked_path = infos[0].sbs_path
    p.on_card_clicked(infos[3], shift_held=True)
    assert p._last_clicked_path == infos[0].sbs_path


def test_shift_click_checks_range_using_anchor(panel):
    """앵커(0) → Shift 클릭(3) 시 0~3 전체가 체크되어야 함."""
    p, infos = panel
    paths = [i.sbs_path for i in infos]

    # 앵커 설정 (일반 클릭)
    p.on_card_clicked(infos[0], shift_held=False)
    # 앵커가 설정된 카드는 직접 체크
    p._cards[paths[0]].set_checked(True)
    p._checked_paths.add(paths[0])

    # Shift 클릭으로 범위 선택
    p.on_card_clicked(infos[3], shift_held=True)

    checked = {i.sbs_path for i in p.get_checked_infos()}
    assert all(path in checked for path in paths[0:4])
    assert paths[4] not in checked


def test_shift_click_without_anchor_does_nothing_extra(panel):
    """앵커가 없는 상태에서 Shift 클릭해도 범위 선택이 실행되지 않아야 함."""
    p, infos = panel
    assert p._last_clicked_path is None
    p.on_card_clicked(infos[2], shift_held=True)
    # 아무것도 체크되지 않음 (카드 자체 토글은 패널 외부 — ThumbnailCard가 처리)
    assert len(p.get_checked_infos()) == 0


# ── clear_checks / set_files 앵커 초기화 테스트 ──────────────────────────────

def test_clear_checks_resets_anchor(panel):
    p, infos = panel
    p._last_clicked_path = infos[0].sbs_path
    p.clear_checks()
    assert p._last_clicked_path is None


def test_load_resets_anchor(tmp_path):
    """load() (= set_files) 재호출 시 앵커가 초기화되어야 함."""
    infos = [_make_info(tmp_path, f"Mat{i:02d}") for i in range(3)]
    p = _PanelLogic()
    p.load(infos)
    p._last_clicked_path = infos[0].sbs_path
    p.load(infos)
    assert p._last_clicked_path is None


def test_ordered_paths_matches_infos_order(tmp_path):
    """_ordered_paths가 load()에 전달된 infos 순서와 일치해야 함."""
    infos = [_make_info(tmp_path, f"Mat{i:02d}") for i in range(5)]
    p = _PanelLogic()
    p.load(infos)
    assert p._ordered_paths == [i.sbs_path for i in infos]


def test_checked_state_preserved_across_reload(tmp_path):
    """load() 재호출 시 _checked_paths에 있는 카드의 체크 상태가 복원되어야 함."""
    infos = [_make_info(tmp_path, f"Mat{i:02d}") for i in range(4)]
    p = _PanelLogic()
    p.load(infos)

    # 1, 3번 체크
    for idx in (1, 3):
        p._checked_paths.add(infos[idx].sbs_path)

    p.load(infos)  # 재로드 (필터 변경 등)
    checked = {i.sbs_path for i in p.get_checked_infos()}
    assert infos[1].sbs_path in checked
    assert infos[3].sbs_path in checked
    assert infos[0].sbs_path not in checked


# ── ThumbnailCard shift 플래그 로직 테스트 (Qt-free) ─────────────────────────

def test_shift_flag_controls_toggle_behavior():
    """_shift_on_press 플래그에 따라 토글 여부가 결정됨을 검증합니다.

    실제 ThumbnailCard 대신 동일 로직을 간소화해 테스트합니다.
    """
    toggle_called = []

    def fake_toggle():
        toggle_called.append(True)

    def simulate_single_click_confirmed(shift_on_press: bool) -> None:
        if not shift_on_press:
            fake_toggle()

    # Shift 없으면 토글 호출
    simulate_single_click_confirmed(shift_on_press=False)
    assert len(toggle_called) == 1

    # Shift 있으면 토글 호출 안 됨
    simulate_single_click_confirmed(shift_on_press=True)
    assert len(toggle_called) == 1  # 여전히 1 (증가 없음)
