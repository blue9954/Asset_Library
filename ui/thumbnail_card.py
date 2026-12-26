"""
ui/thumbnail_card.py — 개별 썸네일 카드 위젯
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget,
)

from core.scanner import SBSFileInfo


# ── 별점 클릭 레이블 ──────────────────────────────────────────────────────────

class _StarLabel(QLabel):
    """클릭 이벤트를 카드 위젯으로 전파하지 않는 별 레이블."""
    star_clicked = Signal(int)   # 클릭된 별 번호 (1–5)

    def __init__(self, n: int, parent=None):
        super().__init__(parent)
        self._n = n
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()   # ThumbnailCard 로 전파 차단
            self.star_clicked.emit(self._n)


# ── 별점 위젯 ─────────────────────────────────────────────────────────────────

class _StarWidget(QWidget):
    """0–5 별점을 표시하고 클릭으로 변경하는 위젯."""
    rating_changed = Signal(int)

    _STAR_FILLED = "★"
    _STAR_EMPTY  = "☆"
    _COLOR_ON    = "#ffc107"
    _COLOR_OFF   = "#555555"

    def __init__(self, rating: int = 0, parent=None):
        super().__init__(parent)
        self._rating = rating
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        font = QFont()
        font.setPointSize(11)

        self._labels: list[_StarLabel] = []
        for n in range(1, 6):
            lbl = _StarLabel(n, self)
            lbl.setFont(font)
            lbl.setFixedSize(18, 18)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.star_clicked.connect(self._on_star_clicked)
            self._labels.append(lbl)
            layout.addWidget(lbl)
        layout.addStretch()

        self._refresh()

    def set_rating(self, rating: int) -> None:
        self._rating = rating
        self._refresh()

    @property
    def rating(self) -> int:
        return self._rating

    def _refresh(self) -> None:
        for i, lbl in enumerate(self._labels):
            filled = i < self._rating
            lbl.setText(self._STAR_FILLED if filled else self._STAR_EMPTY)
            lbl.setStyleSheet(
                f"color: {self._COLOR_ON};" if filled
                else f"color: {self._COLOR_OFF};"
            )

    def _on_star_clicked(self, n: int) -> None:
        # 같은 별 재클릭 → 별점 해제
        new_rating = 0 if self._rating == n else n
        self._rating = new_rating
        self._refresh()
        self.rating_changed.emit(new_rating)

    def mousePressEvent(self, event) -> None:
        event.accept()   # 빈 공간 클릭도 카드로 전파 차단


# ── 썸네일 카드 ───────────────────────────────────────────────────────────────

class ThumbnailCard(QWidget):
    """
    썸네일 이미지 + 파일명 + 별점을 표시하는 카드 위젯.

    Signals
    -------
    clicked(SBSFileInfo, shift_held)     단일 클릭
    double_clicked(SBSFileInfo)          더블 클릭
    check_toggled(SBSFileInfo, bool)     체크 상태 변경
    rating_changed(SBSFileInfo, int)     별점 변경 (0–5)
    favorite_toggled(SBSFileInfo)        즐겨찾기 토글 요청
    """
    clicked                      = Signal(object, bool)
    double_clicked               = Signal(object)
    check_toggled                = Signal(object, bool)
    export_requested             = Signal(object)
    export_render_requested      = Signal(object)
    register_basecolor_requested = Signal(object)
    pick_thumbnail_requested     = Signal(object)
    open_textures_requested      = Signal(object)
    rating_changed               = Signal(object, int)   # (info, stars)
    favorite_toggled             = Signal(object)        # info

    _BORDER_NORMAL   = "transparent"
    _BORDER_SELECTED = "#555555"
    _BORDER_CHANGED  = "#d4a017"

    _BADGE_SIZE = 28   # 체크 배지 크기
    _FAV_SIZE   = 20   # 즐겨찾기 배지 크기

    def __init__(self, info: SBSFileInfo, card_size: int = 196, parent=None):
        super().__init__(parent)
        self._info           = info
        self._card_size      = card_size
        self._selected       = False
        self._checked        = False
        self._shift_on_press = False

        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.timeout.connect(self._on_single_click_confirmed)

        self._setup_ui()
        self._load_thumbnail()

    # ── 공개 프로퍼티 ─────────────────────────────

    @property
    def info(self) -> SBSFileInfo:
        return self._info

    @property
    def is_checked(self) -> bool:
        return self._checked

    @property
    def has_pending_click(self) -> bool:
        """더블클릭 여부를 기다리는 중인 클릭이 있으면 True."""
        return self._click_timer.isActive()

    @staticmethod
    def size_for(card_size: int) -> QSize:
        """썸네일 크기에 대한 카드 전체 크기 (이름·별점 행 포함)."""
        return QSize(card_size + 8, card_size + 52)

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self._update_border()

    def set_checked(self, checked: bool) -> None:
        self._checked = checked
        self._check_overlay.setVisible(checked)
        self._update_border()

    def toggle_checked(self) -> None:
        self.set_checked(not self._checked)
        self.check_toggled.emit(self._info, self._checked)

    # ── UI 구성 ───────────────────────────────────

    def _setup_ui(self) -> None:
        self.setFixedSize(self.size_for(self._card_size))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        modified = self._info.modified_at.strftime("%Y-%m-%d  %H:%M:%S")
        self.setToolTip(f"{self._info.sbs_path}\n수정일: {modified}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        # 썸네일 이미지 레이블
        self._img_label = QLabel()
        self._img_label.setFixedSize(self._card_size, self._card_size)
        self._img_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._img_label.setScaledContents(False)
        layout.addWidget(self._img_label)

        # 체크 배지 (좌상단)
        self._check_overlay = QLabel(self._img_label)
        self._check_overlay.setPixmap(self._make_check_badge(self._BADGE_SIZE))
        self._check_overlay.setGeometry(4, 4, self._BADGE_SIZE, self._BADGE_SIZE)
        self._check_overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._check_overlay.hide()

        # 즐겨찾기 배지 (우상단)
        self._fav_overlay = QLabel(self._img_label)
        self._fav_overlay.setPixmap(self._make_fav_badge(self._FAV_SIZE))
        self._fav_overlay.setGeometry(
            self._card_size - self._FAV_SIZE - 4, 4,
            self._FAV_SIZE, self._FAV_SIZE,
        )
        self._fav_overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._fav_overlay.hide()

        # 파일명 레이블
        self._name_label = QLabel(self._info.stem)
        self._name_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._name_label.setMaximumWidth(self._card_size)
        font = QFont()
        font.setPointSize(9)
        self._name_label.setFont(font)
        self._name_label.setWordWrap(False)
        self._name_label.setTextFormat(Qt.TextFormat.PlainText)
        metrics = self._name_label.fontMetrics()
        elided  = metrics.elidedText(
            self._info.stem, Qt.TextElideMode.ElideRight, self._card_size
        )
        self._name_label.setText(elided)
        layout.addWidget(self._name_label)

        # 별점 위젯
        self._star_widget = _StarWidget(getattr(self._info, "rating", 0))
        self._star_widget.rating_changed.connect(self._on_rating_changed)
        layout.addWidget(self._star_widget)

        # 즐겨찾기 상태 초기화
        self._refresh_fav_badge()

        self._update_border()

    def _load_thumbnail(self) -> None:
        if self._info.has_thumbnail:
            pixmap = QPixmap(str(self._info.thumbnail_path))
            if not pixmap.isNull():
                scaled = pixmap.scaled(
                    self._card_size, self._card_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._img_label.setPixmap(scaled)
                return
        self._show_placeholder()

    def _show_placeholder(self) -> None:
        pm = QPixmap(self._card_size, self._card_size)
        pm.fill(QColor("#2d2d30"))
        painter = QPainter(pm)
        painter.setPen(QPen(QColor("#555555")))
        painter.setFont(QFont("Segoe UI", 10))
        text = "렌더 필요" if not self._info.has_thumbnail else "로드 실패"
        painter.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, text)
        painter.end()
        self._img_label.setPixmap(pm)

    def refresh(self, info: SBSFileInfo) -> None:
        """파일 정보 갱신 후 썸네일 + 별점 재로드."""
        self._info = info
        modified = info.modified_at.strftime("%Y-%m-%d  %H:%M:%S")
        self.setToolTip(f"{info.sbs_path}\n수정일: {modified}")
        self._load_thumbnail()
        self._star_widget.set_rating(getattr(info, "rating", 0))
        self._refresh_fav_badge()
        self._update_border()

    def _refresh_fav_badge(self) -> None:
        from core.favorites import is_favorite
        self._fav_overlay.setVisible(is_favorite(self._info.sbs_path))

    # ── 배지 픽스맵 생성 ──────────────────────────

    @staticmethod
    def _make_check_badge(size: int) -> QPixmap:
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        m = 2
        p.setBrush(QBrush(QColor("#007acc")))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(m, m, size - 2 * m, size - 2 * m)
        pen = QPen(QColor("white"), 2.5)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        s = size / 28.0
        p.drawLine(int(7 * s), int(14 * s), int(12 * s), int(19 * s))
        p.drawLine(int(12 * s), int(19 * s), int(21 * s), int(9 * s))
        p.end()
        return pm

    @staticmethod
    def _make_fav_badge(size: int) -> QPixmap:
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        m = 2
        p.setBrush(QBrush(QColor("#ffc107")))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(m, m, size - 2 * m, size - 2 * m)
        p.setPen(QPen(Qt.GlobalColor.transparent))
        font = QFont()
        font.setPointSize(int(size * 0.55))
        p.setFont(font)
        p.setPen(QPen(QColor("#222222")))
        p.drawText(pm.rect(), Qt.AlignmentFlag.AlignCenter, "★")
        p.end()
        return pm

    def _update_border(self) -> None:
        if self._checked:
            color = self._BORDER_SELECTED
        elif self._info.hash_changed:
            color = self._BORDER_CHANGED
        else:
            color = self._BORDER_NORMAL
        self.setStyleSheet(
            f"ThumbnailCard {{ border: 2px solid {color}; border-radius: 4px; }}"
        )

    # ── 이벤트 ────────────────────────────────────

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._shift_on_press = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            self._click_timer.start(QApplication.doubleClickInterval())
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_timer.stop()
            self.double_clicked.emit(self._info)
        super().mouseDoubleClickEvent(event)

    def _on_single_click_confirmed(self) -> None:
        if not self._shift_on_press:
            self.toggle_checked()
        self.clicked.emit(self._info, self._shift_on_press)

    def _on_rating_changed(self, stars: int) -> None:
        from core.rater import set_rating
        set_rating(self._info.sbs_path, stars)
        from dataclasses import replace
        self._info = replace(self._info, rating=stars)
        self.rating_changed.emit(self._info, stars)

    def contextMenuEvent(self, event) -> None:
        from PySide6.QtWidgets import QMenu
        from core.favorites import is_favorite, toggle_favorite
        from utils.file_ops import copy_to_clipboard, open_in_explorer, show_file_properties

        file_type = getattr(self._info, "file_type", "SBS")
        fav_label = "☆ 즐겨찾기 해제" if is_favorite(self._info.sbs_path) else "★ 즐겨찾기 등록"
        menu = QMenu(self)

        if file_type == "SPP":
            act_folder     = menu.addAction("폴더 열기 (탐색기)")
            act_fav        = menu.addAction(fav_label)
            menu.addSeparator()
            act_open_sp    = menu.addAction("Substance Painter로 열기")
            act_tex_folder = menu.addAction("텍스처 폴더 열기")
            act_pick_thumb = menu.addAction("이미지로 썸네일 등록…")
            menu.addSeparator()
            act_copy_spp   = menu.addAction("SPP 경로 복사")
            menu.addSeparator()
            act_info_spp   = menu.addAction("파일 정보 보기")

            has_tex = getattr(self._info, "textures_dir", None)
            act_tex_folder.setEnabled(bool(has_tex))

            chosen = menu.exec(event.globalPos())
            if chosen == act_folder:
                open_in_explorer(self._info.sbs_path.parent)
            elif chosen == act_fav:
                toggle_favorite(self._info.sbs_path)
                self._refresh_fav_badge()
                self.favorite_toggled.emit(self._info)
            elif chosen == act_open_sp:
                self.double_clicked.emit(self._info)
            elif chosen == act_tex_folder:
                open_in_explorer(self._info.textures_dir)
            elif chosen == act_pick_thumb:
                self.pick_thumbnail_requested.emit(self._info)
            elif chosen == act_copy_spp:
                copy_to_clipboard(str(self._info.sbs_path))
            elif chosen == act_info_spp:
                show_file_properties(self._info.sbs_path)

        elif file_type == "BLEND":
            act_folder     = menu.addAction("폴더 열기 (탐색기)")
            act_fav        = menu.addAction(fav_label)
            menu.addSeparator()
            act_open_blend = menu.addAction("Blender로 열기")
            act_pick_thumb = menu.addAction("이미지로 썸네일 등록…")
            menu.addSeparator()
            act_copy_blend = menu.addAction("경로 복사")
            menu.addSeparator()
            act_info_blend = menu.addAction("파일 정보 보기")

            chosen = menu.exec(event.globalPos())
            if chosen == act_folder:
                open_in_explorer(self._info.sbs_path.parent)
            elif chosen == act_fav:
                toggle_favorite(self._info.sbs_path)
                self._refresh_fav_badge()
                self.favorite_toggled.emit(self._info)
            elif chosen == act_open_blend:
                self.double_clicked.emit(self._info)
            elif chosen == act_pick_thumb:
                self.pick_thumbnail_requested.emit(self._info)
            elif chosen == act_copy_blend:
                copy_to_clipboard(str(self._info.sbs_path))
            elif chosen == act_info_blend:
                show_file_properties(self._info.sbs_path)

        elif file_type == "PSD":
            from utils.file_ops import convert_to_jpg
            act_folder      = menu.addAction("폴더 열기 (탐색기)")
            act_fav         = menu.addAction(fav_label)
            menu.addSeparator()
            act_open_psd    = menu.addAction("기본 앱으로 열기")
            act_convert_jpg = menu.addAction("JPG 변환")
            act_pick_thumb  = menu.addAction("이미지로 썸네일 등록…")
            menu.addSeparator()
            act_copy_psd    = menu.addAction("경로 복사")
            menu.addSeparator()
            act_info_psd    = menu.addAction("파일 정보 보기")

            chosen = menu.exec(event.globalPos())
            if chosen == act_folder:
                open_in_explorer(self._info.sbs_path.parent)
            elif chosen == act_fav:
                toggle_favorite(self._info.sbs_path)
                self._refresh_fav_badge()
                self.favorite_toggled.emit(self._info)
            elif chosen == act_open_psd:
                self.double_clicked.emit(self._info)
            elif chosen == act_convert_jpg:
                from PySide6.QtWidgets import QMessageBox
                out = convert_to_jpg(self._info.sbs_path)
                if out:
                    QMessageBox.information(
                        self, "JPG 변환 완료",
                        f"저장 완료:\n{out}",
                    )
                    open_in_explorer(out.parent)
                else:
                    QMessageBox.warning(self, "JPG 변환 실패", "변환에 실패했습니다.")
            elif chosen == act_pick_thumb:
                self.pick_thumbnail_requested.emit(self._info)
            elif chosen == act_copy_psd:
                copy_to_clipboard(str(self._info.sbs_path))
            elif chosen == act_info_psd:
                show_file_properties(self._info.sbs_path)

        elif file_type == "JPG":
            from utils.file_ops import convert_to_jpg
            act_folder      = menu.addAction("폴더 열기 (탐색기)")
            act_fav         = menu.addAction(fav_label)
            menu.addSeparator()
            act_open_jpg    = menu.addAction("기본 앱으로 열기")
            act_convert_jpg = menu.addAction("JPG 변환 (최고 품질 재저장)")
            act_pick_thumb  = menu.addAction("이미지로 썸네일 등록…")
            menu.addSeparator()
            act_copy_jpg    = menu.addAction("경로 복사")
            menu.addSeparator()
            act_info_jpg    = menu.addAction("파일 정보 보기")

            chosen = menu.exec(event.globalPos())
            if chosen == act_folder:
                open_in_explorer(self._info.sbs_path.parent)
            elif chosen == act_fav:
                toggle_favorite(self._info.sbs_path)
                self._refresh_fav_badge()
                self.favorite_toggled.emit(self._info)
            elif chosen == act_open_jpg:
                self.double_clicked.emit(self._info)
            elif chosen == act_convert_jpg:
                from PySide6.QtWidgets import QMessageBox
                out = convert_to_jpg(self._info.sbs_path)
                if out:
                    QMessageBox.information(
                        self, "JPG 재저장 완료",
                        f"최고 품질로 저장 완료:\n{out}",
                    )
                    open_in_explorer(out.parent)
                else:
                    QMessageBox.warning(self, "JPG 재저장 실패", "변환에 실패했습니다.")
            elif chosen == act_pick_thumb:
                self.pick_thumbnail_requested.emit(self._info)
            elif chosen == act_copy_jpg:
                copy_to_clipboard(str(self._info.sbs_path))
            elif chosen == act_info_jpg:
                show_file_properties(self._info.sbs_path)

        elif file_type == "FBX":
            act_folder      = menu.addAction("폴더 열기 (탐색기)")
            act_fav         = menu.addAction(fav_label)
            menu.addSeparator()
            act_open_fbx    = menu.addAction("탐색기에서 선택")
            act_pick_thumb  = menu.addAction("이미지로 썸네일 등록…")
            menu.addSeparator()
            act_copy_fbx    = menu.addAction("경로 복사")
            menu.addSeparator()
            act_info_fbx    = menu.addAction("파일 정보 보기")

            chosen = menu.exec(event.globalPos())
            if chosen == act_folder:
                open_in_explorer(self._info.sbs_path.parent)
            elif chosen == act_fav:
                toggle_favorite(self._info.sbs_path)
                self._refresh_fav_badge()
                self.favorite_toggled.emit(self._info)
            elif chosen == act_open_fbx:
                self.double_clicked.emit(self._info)
            elif chosen == act_pick_thumb:
                self.pick_thumbnail_requested.emit(self._info)
            elif chosen == act_copy_fbx:
                copy_to_clipboard(str(self._info.sbs_path))
            elif chosen == act_info_fbx:
                show_file_properties(self._info.sbs_path)

        elif file_type == "HIP":
            act_folder      = menu.addAction("폴더 열기 (탐색기)")
            act_fav         = menu.addAction(fav_label)
            menu.addSeparator()
            act_open_hip    = menu.addAction("기본 앱으로 열기 (Houdini)")
            act_pick_thumb  = menu.addAction("이미지로 썸네일 등록…")
            menu.addSeparator()
            act_copy_hip    = menu.addAction("경로 복사")
            menu.addSeparator()
            act_info_hip    = menu.addAction("파일 정보 보기")

            chosen = menu.exec(event.globalPos())
            if chosen == act_folder:
                open_in_explorer(self._info.sbs_path.parent)
            elif chosen == act_fav:
                toggle_favorite(self._info.sbs_path)
                self._refresh_fav_badge()
                self.favorite_toggled.emit(self._info)
            elif chosen == act_open_hip:
                self.double_clicked.emit(self._info)
            elif chosen == act_pick_thumb:
                self.pick_thumbnail_requested.emit(self._info)
            elif chosen == act_copy_hip:
                copy_to_clipboard(str(self._info.sbs_path))
            elif chosen == act_info_hip:
                show_file_properties(self._info.sbs_path)

        else:
            # SD 모드
            menu.addSection("탐색")
            act_folder_sd  = menu.addAction("폴더 열기 (탐색기)")
            act_info_sd    = menu.addAction("파일 정보 보기")
            menu.addSection("썸네일 / 텍스처")
            act_register_bc   = menu.addAction("BaseColor 자동 추출 및 썸네일 등록")
            act_pick_thumb    = menu.addAction("BaseColor로 썸네일 등록…")
            act_export        = menu.addAction("모든 텍스처 내보내기…")
            act_export_render = menu.addAction("모든 텍스처 내보내고 썸네일 생성")
            menu.addSection("클립보드")
            act_copy_sbsar = menu.addAction("SBSAR 경로 복사")
            act_copy_sbs   = menu.addAction("SBS 경로 복사")
            menu.addSection("관리")
            act_fav_sd = menu.addAction(fav_label)

            chosen = menu.exec(event.globalPos())
            if chosen == act_folder_sd:
                open_in_explorer(self._info.sbs_path.parent)
            elif chosen == act_info_sd:
                show_file_properties(self._info.sbs_path)
            elif chosen == act_fav_sd:
                toggle_favorite(self._info.sbs_path)
                self._refresh_fav_badge()
                self.favorite_toggled.emit(self._info)
            elif chosen == act_export:
                self.export_requested.emit(self._info)
            elif chosen == act_export_render:
                self.export_render_requested.emit(self._info)
            elif chosen == act_register_bc:
                self.register_basecolor_requested.emit(self._info)
            elif chosen == act_pick_thumb:
                self.pick_thumbnail_requested.emit(self._info)
            elif chosen == act_copy_sbsar and self._info.sbsar_path:
                copy_to_clipboard(str(self._info.sbsar_path))
            elif chosen == act_copy_sbs:
                copy_to_clipboard(str(self._info.sbs_path))
