"""
ui/thumbnail_grid_panel.py — 썸네일 그리드 패널
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout, QLabel, QScrollArea, QSizePolicy, QSplitter, QVBoxLayout,
    QWidget,
)

from core.scanner import SBSFileInfo
from .tag_bar_panel import TagBarPanel
from .thumbnail_card import ThumbnailCard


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
        self._cards: dict[Path, ThumbnailCard] = {}
        self._ordered_paths: list[Path] = []     # 그리드 순서대로 정렬된 경로
        self._selected_path: Path | None = None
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
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        grid_layout.addWidget(self._scroll)

        self._container = QWidget()
        self._container.installEventFilter(self)
        self._scroll.setWidget(self._container)

        self._grid = QGridLayout(self._container)
        self._grid.setSpacing(8)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)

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
        self._clear_grid()
        self._cards.clear()
        self._ordered_paths = []
        self._selected_path = None
        self._last_clicked_path = None

        if not infos:
            self._empty_label.show()
            return
        self._empty_label.hide()

        cols = self._columns or self._auto_columns()
        for i, info in enumerate(infos):
            card = ThumbnailCard(info, self._card_size)
            card.clicked.connect(self._on_card_clicked)
            card.double_clicked.connect(self._on_card_double_clicked)
            card.check_toggled.connect(self._on_check_toggled)
            card.export_requested.connect(self.export_requested)
            card.export_render_requested.connect(self.export_render_requested)
            card.register_basecolor_requested.connect(self.register_basecolor_requested)
            card.pick_thumbnail_requested.connect(self.pick_thumbnail_requested)
            card.rating_changed.connect(self.rating_changed)
            card.favorite_toggled.connect(self.favorite_toggled)
            # 필터 재적용 시 체크 상태 복원
            if info.sbs_path in self._checked_paths:
                card.set_checked(True)
            self._grid.addWidget(card, i // cols, i % cols)
            self._cards[info.sbs_path] = card
            self._ordered_paths.append(info.sbs_path)

    def get_checked_infos(self) -> list[SBSFileInfo]:
        """현재 체크된 카드의 SBSFileInfo 목록을 반환합니다."""
        return [
            card.info
            for path, card in self._cards.items()
            if path in self._checked_paths and card.is_checked
        ]

    def clear_checks(self) -> None:
        """모든 카드의 체크를 해제합니다."""
        self._checked_paths.clear()
        self._last_clicked_path = None
        for card in self._cards.values():
            card.set_checked(False)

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
        """단일 카드의 썸네일을 갱신합니다."""
        card = self._cards.get(info.sbs_path)
        if card:
            card.refresh(info)

    def set_card_size(self, size: int) -> None:
        self._card_size = size
        infos = [c.info for c in self._cards.values()]
        self.set_files(infos)

    # ── 내부 ──────────────────────────────────────
    def _auto_columns(self) -> int:
        """현재 너비에 맞는 열 수 계산 (최소 1)."""
        width = self._scroll.viewport().width()
        spacing = self._grid.spacing()
        col_width = self._card_size + 8 + spacing
        return max(1, width // col_width)

    def _clear_grid(self) -> None:
        while self._grid.count():
            item = self._grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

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
        for path in self._ordered_paths[start : end + 1]:
            card = self._cards.get(path)
            if card and not card.is_checked:
                card.set_checked(True)
                self._checked_paths.add(path)

    def _on_card_double_clicked(self, info: SBSFileInfo) -> None:
        self.card_double_clicked.emit(info)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._cards:
            saved_anchor = self._last_clicked_path
            infos = [c.info for c in self._cards.values()]
            self.set_files(infos)
            self._last_clicked_path = saved_anchor

    def eventFilter(self, obj, event) -> bool:
        if obj is self._container and event.type() == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.LeftButton:
                # childAt이 None이면 카드가 없는 진짜 빈 공간 클릭
                if self._container.childAt(event.pos()) is None:
                    self.clear_checks()
        return super().eventFilter(obj, event)
