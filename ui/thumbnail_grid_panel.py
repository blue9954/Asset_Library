"""
ui/thumbnail_grid_panel.py — 썸네일 그리드 패널

파일이 수만 개여도 멈추지 않도록 화면에 보이는 줄(위아래 여유 1줄 포함)의 카드만 만듭니다.
체크 상태와 파일 정보의 기준은 카드 위젯이 아니라 패널의 _checked_paths / _infos 입니다.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QLabel, QScrollArea, QSplitter, QVBoxLayout, QWidget,
)

from core.scanner import SBSFileInfo
from .tag_bar_panel import TagBarPanel
from .thumbnail_card import ThumbnailCard

_MARGIN      = 9   # 그리드 바깥 여백
_SPACING     = 8   # 카드 간격
_BUFFER_ROWS = 1   # 화면 위아래로 미리 만들어 둘 줄 수


class ThumbnailGridPanel(QWidget):
    """
    SBSFileInfo 목록을 그리드 카드로 표시합니다.

    Signals
    -------
    card_clicked(SBSFileInfo)
    card_double_clicked(SBSFileInfo)
    tag_selected(object)        str = 태그 클릭, None = 전체 보기
    """
    card_clicked                 = Signal(object)
    card_double_clicked          = Signal(object)
    tag_selected                 = Signal(object)
    export_requested             = Signal(object)
    export_render_requested      = Signal(object)
    register_basecolor_requested = Signal(object)
    pick_thumbnail_requested     = Signal(object)
    rating_changed               = Signal(object, int)   # (info, stars)
    favorite_toggled             = Signal(object)        # info

    def __init__(self, card_size: int = 196, columns: int = 0, parent=None):
        super().__init__(parent)
        self._card_size        = card_size
        self._columns          = columns   # 0 = 자동
        self._infos: dict[Path, SBSFileInfo] = {}    # 표시 대상 전체
        self._cards: dict[Path, ThumbnailCard] = {}  # 현재 만들어진(보이는) 카드만
        self._ordered_paths: list[Path] = []     # 그리드 순서대로 정렬된 경로
        self._cols             = 1
        self._in_relayout      = False
        self._relayout_again   = False
        self._checked_paths: set[Path] = set()   # 체크된 카드 경로 집합
        self._last_clicked_path: Path | None = None  # Shift 범위 선택 앵커
        self._setup_ui()

    def _setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 태그 바 / 그리드를 수직 스플리터로 분리 (드래그로 크기 조절 가능)
        self._splitter = QSplitter(Qt.Orientation.Vertical)
        self._splitter.setChildrenCollapsible(False)
        outer.addWidget(self._splitter)

        # ── 상단: 태그 바
        self._tag_bar = TagBarPanel()
        self._tag_bar.tag_selected.connect(self.tag_selected)
        self._splitter.addWidget(self._tag_bar)

        # ── 하단: 썸네일 그리드
        grid_widget = QWidget()
        grid_layout = QVBoxLayout(grid_widget)
        grid_layout.setContentsMargins(0, 0, 0, 0)
        grid_layout.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(False)   # 컨테이너 크기는 _relayout 이 계산
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        grid_layout.addWidget(self._scroll)

        self._container = QWidget()
        self._container.installEventFilter(self)
        self._scroll.setWidget(self._container)

        self._scroll.viewport().installEventFilter(self)
        self._scroll.verticalScrollBar().valueChanged.connect(self._update_visible_cards)

        self._empty_label = QLabel("표시할 파일이 없습니다.")
        self._empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_label.setObjectName("dim")
        self._empty_label.hide()
        grid_layout.addWidget(self._empty_label)

        self._splitter.addWidget(grid_widget)

        # 초기 비율: 태그 바 80px, 나머지는 그리드
        self._splitter.setSizes([80, 9999])
        self._splitter.setStretchFactor(0, 0)
        self._splitter.setStretchFactor(1, 1)

    # ── 공개 API ──────────────────────────────────
    def set_files(self, infos: list[SBSFileInfo]) -> None:
        """파일 목록을 설정하고 그리드를 다시 그립니다."""
        self._discard_cards()
        self._infos = {info.sbs_path: info for info in infos}
        self._ordered_paths = list(self._infos)
        self._last_clicked_path = None
        self._empty_label.setVisible(not infos)
        self._relayout()

    def get_checked_infos(self) -> list[SBSFileInfo]:
        """표시 대상 중 체크된 파일 목록을 반환합니다 (화면 밖의 파일 포함)."""
        return [info for path, info in self._infos.items() if path in self._checked_paths]

    def clear_checks(self) -> None:
        """모든 카드의 체크를 해제합니다."""
        self._checked_paths.clear()
        self._last_clicked_path = None
        self._sync_checks()

    def set_tag_counts(self, counts: Counter[str]) -> None:
        """태그 빈도 데이터를 태그 바에 전달합니다."""
        self._tag_bar.set_tags(counts)

    def clear_tags(self) -> None:
        """태그 바를 초기화합니다."""
        self._tag_bar.clear()

    def reset_tag_selection(self) -> None:
        """카운트는 유지하고 태그 선택만 초기화합니다."""
        self._tag_bar.reset_selection()

    def refresh_card(self, info: SBSFileInfo) -> None:
        """파일 정보를 갱신합니다. 화면 밖이면 카드가 다시 만들어질 때 반영됩니다."""
        if info.sbs_path not in self._infos:
            return
        self._infos[info.sbs_path] = info
        card = self._cards.get(info.sbs_path)
        if card:
            card.refresh(info)

    def set_card_size(self, size: int) -> None:
        if size == self._card_size:
            return
        self._card_size = size
        self._discard_cards()
        self._relayout()

    # ── 배치 ──────────────────────────────────────
    def _cell_size(self) -> tuple[int, int]:
        """간격을 포함한 카드 한 칸의 크기."""
        size = ThumbnailCard.size_for(self._card_size)
        return size.width() + _SPACING, size.height() + _SPACING

    def _auto_columns(self) -> int:
        """현재 너비에 맞는 열 수 계산 (최소 1)."""
        usable = self._scroll.viewport().width() - 2 * _MARGIN + _SPACING
        return max(1, usable // self._cell_size()[0])

    def _card_pos(self, index: int) -> QPoint:
        row, col = divmod(index, self._cols)
        cell_w, cell_h = self._cell_size()
        return QPoint(_MARGIN + col * cell_w, _MARGIN + row * cell_h)

    def _relayout(self) -> None:
        """열 수와 전체 높이를 다시 계산하고 보이는 카드를 배치합니다."""
        if self._in_relayout:   # 스크롤바가 나타나거나 사라지며 뷰포트 너비가 바뀐 경우
            self._relayout_again = True
            return
        self._in_relayout = True
        try:
            for _ in range(3):
                self._relayout_again = False
                self._resize_container()
                if not self._relayout_again:
                    break
        finally:
            self._in_relayout = False

        self._update_visible_cards()

    def _resize_container(self) -> None:
        self._cols = self._columns or self._auto_columns()
        rows = -(-len(self._ordered_paths) // self._cols)
        cell_w, cell_h = self._cell_size()
        width  = 2 * _MARGIN + self._cols * cell_w - _SPACING if rows else 0
        height = 2 * _MARGIN + rows * cell_h - _SPACING if rows else 0
        # 빈 공간 클릭(체크 해제)을 받도록 뷰포트보다 작아지지 않게 함
        viewport = self._scroll.viewport()
        self._container.resize(max(width, viewport.width()), max(height, viewport.height()))

    def _visible_range(self) -> range:
        cell_h = self._cell_size()[1]
        top    = self._scroll.verticalScrollBar().value() - _MARGIN
        bottom = top + self._scroll.viewport().height()
        first  = max(0, top // cell_h - _BUFFER_ROWS) * self._cols
        last   = (bottom // cell_h + 1 + _BUFFER_ROWS) * self._cols
        return range(first, min(max(first, last), len(self._ordered_paths)))

    def _update_visible_cards(self) -> None:
        """화면을 벗어난 카드를 버리고, 새로 보이는 카드를 만듭니다."""
        if self._in_relayout:
            return
        visible = self._visible_range()
        wanted  = {self._ordered_paths[i]: i for i in visible}

        for path in [p for p in self._cards if p not in wanted]:
            card = self._cards[path]
            # 더블클릭 판정을 기다리는 클릭이 스크롤로 사라지지 않게 함
            if card.has_pending_click:
                card.move(self._card_pos(self._ordered_paths.index(path)))
            else:
                self._discard_card(path)

        for path, index in wanted.items():
            card = self._cards.get(path)
            if card is None:
                card = self._cards[path] = self._create_card(self._infos[path])
            card.move(self._card_pos(index))
            card.show()

    # ── 카드 생성/제거 ────────────────────────────
    def _create_card(self, info: SBSFileInfo) -> ThumbnailCard:
        card = ThumbnailCard(info, self._card_size, self._container)
        card.clicked.connect(self._on_card_clicked)
        card.double_clicked.connect(self._on_card_double_clicked)
        card.check_toggled.connect(self._on_check_toggled)
        card.export_requested.connect(self.export_requested)
        card.export_render_requested.connect(self.export_render_requested)
        card.register_basecolor_requested.connect(self.register_basecolor_requested)
        card.pick_thumbnail_requested.connect(self.pick_thumbnail_requested)
        card.rating_changed.connect(self._on_card_rating_changed)
        card.favorite_toggled.connect(self.favorite_toggled)
        if info.sbs_path in self._checked_paths:
            card.set_checked(True)
        return card

    def _discard_card(self, path: Path) -> None:
        card = self._cards.pop(path)
        card.hide()
        card.deleteLater()

    def _discard_cards(self) -> None:
        for path in list(self._cards):
            self._discard_card(path)

    # ── 체크/클릭 ─────────────────────────────────
    def _sync_checks(self) -> None:
        """보이는 카드의 체크 표시를 _checked_paths 에 맞춥니다."""
        for path, card in self._cards.items():
            checked = path in self._checked_paths
            if card.is_checked != checked:
                card.set_checked(checked)

    def _on_card_rating_changed(self, info: SBSFileInfo, stars: int) -> None:
        self._infos[info.sbs_path] = info
        self.rating_changed.emit(info, stars)

    def _on_check_toggled(self, info: SBSFileInfo, checked: bool) -> None:
        if checked:
            self._checked_paths.add(info.sbs_path)
        else:
            self._checked_paths.discard(info.sbs_path)

    def _on_card_clicked(self, info: SBSFileInfo, shift_held: bool) -> None:
        if shift_held and self._last_clicked_path is not None:
            self._range_check(self._last_clicked_path, info.sbs_path)
        else:
            # 일반 토글 — 앵커를 현재 카드로 갱신
            self._last_clicked_path = info.sbs_path
        self.card_clicked.emit(info)

    def _range_check(self, from_path: Path, to_path: Path) -> None:
        """from_path ~ to_path 사이(포함)의 모든 카드를 체크합니다."""
        try:
            i_from = self._ordered_paths.index(from_path)
            i_to   = self._ordered_paths.index(to_path)
        except ValueError:
            return
        start, end = sorted([i_from, i_to])
        self._checked_paths.update(self._ordered_paths[start : end + 1])
        self._sync_checks()

    def _on_card_double_clicked(self, info: SBSFileInfo) -> None:
        self.card_double_clicked.emit(info)

    def eventFilter(self, obj, event) -> bool:
        if obj is self._scroll.viewport() and event.type() == QEvent.Type.Resize:
            self._relayout()
        if obj is self._container and event.type() == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                # childAt이 None이면 카드가 없는 진짜 빈 공간 클릭
                if self._container.childAt(event.position().toPoint()) is None:
                    self.clear_checks()
        return super().eventFilter(obj, event)
