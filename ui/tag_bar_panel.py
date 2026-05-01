"""
ui/tag_bar_panel.py — 태그 필터 바 패널 (AND 다중 선택)

태그 버튼을 클릭하면 AND 조건으로 복수 선택 가능합니다.
활성 태그는 파란 배경, 비활성 태그는 회색 배경으로 시각 구분합니다.
"""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLayout, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

_TOP_N = 20


# ── 플로우 레이아웃 ────────────────────────────────────────────────────────────
class _FlowLayout(QLayout):
    """버튼이 좌→우로 채워지고 넘치면 다음 줄로 내려가는 레이아웃."""

    def __init__(self, parent=None, h_gap: int = 4, v_gap: int = 4):
        super().__init__(parent)
        self._items: list = []
        self._h_gap = h_gap
        self._v_gap = v_gap

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._layout(QRect(0, 0, width, 0), dry_run=True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._layout(rect, dry_run=False)

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _layout(self, rect: QRect, *, dry_run: bool) -> int:
        m = self.contentsMargins()
        x = rect.x() + m.left()
        y = rect.y() + m.top()
        row_h = 0
        right_limit = rect.right() - m.right()

        for item in self._items:
            w = item.sizeHint()
            next_x = x + w.width()
            if next_x > right_limit and row_h > 0:
                x = rect.x() + m.left()
                y += row_h + self._v_gap
                next_x = x + w.width()
                row_h = 0
            if not dry_run:
                item.setGeometry(QRect(QPoint(x, y), w))
            x = next_x + self._h_gap
            row_h = max(row_h, w.height())

        return y + row_h - rect.y() + m.bottom()


# ── 태그 바 패널 ───────────────────────────────────────────────────────────────
class TagBarPanel(QWidget):
    """
    태그 버튼 목록을 표시합니다.
    여러 태그를 클릭하면 AND 조건으로 필터링됩니다.

    Signals
    -------
    tag_selected(object)
        frozenset[str] = 선택된 태그 집합 (AND 필터),
        None           = 전체 보기 (선택 해제)
    """
    tag_selected = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._counts:       Counter[str] = Counter()
        self._recent:       list[str]    = []
        self._active_tags:  set[str]     = set()   # 현재 활성 태그 집합
        self._expanded:     bool         = False
        self._setup_ui()

    # ── UI 구성 ───────────────────────────────────────────────────────────────
    def _setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 2)
        outer.setSpacing(2)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setMinimumHeight(32)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setFrameShape(QScrollArea.Shape.StyledPanel)
        outer.addWidget(self._scroll)

        self._tag_container = QWidget()
        self._tag_container.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
        )
        self._flow = _FlowLayout(self._tag_container, h_gap=4, v_gap=4)
        self._flow.setContentsMargins(4, 4, 4, 4)
        self._scroll.setWidget(self._tag_container)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(4, 0, 4, 0)

        self._lbl_count = QLabel("")
        self._lbl_count.setObjectName("dim")
        bottom.addWidget(self._lbl_count)
        bottom.addStretch()

        self._btn_expand = QPushButton("▼ 모두 보기")
        self._btn_expand.setFixedHeight(18)
        self._btn_expand.setFlat(True)
        self._btn_expand.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_expand.clicked.connect(self._toggle_expand)
        self._btn_expand.hide()
        bottom.addWidget(self._btn_expand)

        outer.addLayout(bottom)

    # ── 공개 API ──────────────────────────────────────────────────────────────
    def set_tags(self, counts: Counter[str]) -> None:
        self._counts = counts
        self._refresh_buttons()

    def clear(self) -> None:
        self._counts = Counter()
        self._active_tags.clear()
        self._recent.clear()
        self._refresh_buttons()

    def reset_selection(self) -> None:
        """카운트는 유지하고 태그 선택만 초기화합니다."""
        self._active_tags.clear()
        self._refresh_buttons()

    # ── 내부 정렬 ─────────────────────────────────────────────────────────────
    def _ordered_tags(self) -> list[str]:
        freq_order = [t for t, _ in self._counts.most_common()]
        recent_set = set(self._recent)
        head = [t for t in self._recent if t in self._counts]
        tail = [t for t in freq_order if t not in recent_set]
        return head + tail

    def _visible_tags(self) -> list[str]:
        ordered = self._ordered_tags()
        return ordered if self._expanded else ordered[:_TOP_N]

    # ── 버튼 렌더링 ───────────────────────────────────────────────────────────
    def _refresh_buttons(self) -> None:
        while self._flow.count():
            item = self._flow.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

        no_selection = len(self._active_tags) == 0

        # "전체" 버튼 — 선택된 태그가 없을 때만 활성(파란색)
        btn_all = QPushButton("전체")
        btn_all.setFixedHeight(28)
        btn_all.setCursor(Qt.CursorShape.PointingHandCursor)
        if not no_selection:
            btn_all.setObjectName("secondary")
        btn_all.clicked.connect(lambda: self._on_tag_clicked(None))
        self._flow.addWidget(btn_all)

        # 태그 버튼들
        for tag in self._visible_tags():
            count   = self._counts[tag]
            active  = tag in self._active_tags
            label   = f"✓ {tag}  {count}" if active else f"{tag}  {count}"
            btn = QPushButton(label)
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(
                f"{tag} (AND 조건 활성 중)" if active
                else f"{tag} — 클릭해 AND 조건에 추가"
            )
            if not active:
                btn.setObjectName("secondary")
            btn.clicked.connect(lambda _chk, t=tag: self._on_tag_clicked(t))
            self._flow.addWidget(btn)

        self._tag_container.updateGeometry()

        total = len(self._counts)
        shown = len(self._visible_tags())

        # 활성 태그 수 표시
        if self._active_tags:
            active_info = f"  |  AND 필터: {len(self._active_tags)}개"
        else:
            active_info = ""
        self._lbl_count.setText(f"태그  {shown} / {total}{active_info}")

        if total > _TOP_N:
            self._btn_expand.show()
            self._btn_expand.setText(
                "▲ 접기" if self._expanded else f"▼ 모두 보기 ({total}개)"
            )
        else:
            self._btn_expand.hide()

    # ── 이벤트 ────────────────────────────────────────────────────────────────
    def _on_tag_clicked(self, tag: str | None) -> None:
        if tag is None:
            # 전체 버튼 → 선택 전부 해제
            self._active_tags.clear()
            self._refresh_buttons()
            self.tag_selected.emit(None)
            return

        # 최근 사용 갱신
        if tag in self._recent:
            self._recent.remove(tag)
        self._recent.insert(0, tag)

        # 토글: 이미 활성이면 제거, 없으면 추가
        if tag in self._active_tags:
            self._active_tags.discard(tag)
        else:
            self._active_tags.add(tag)

        self._refresh_buttons()

        # 선택된 태그가 없어지면 None 발신 (전체 표시)
        if self._active_tags:
            self.tag_selected.emit(frozenset(self._active_tags))
        else:
            self.tag_selected.emit(None)

    def _toggle_expand(self) -> None:
        self._expanded = not self._expanded
        self._refresh_buttons()
