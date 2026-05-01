"""
ui/folder_tree_panel.py — 좌측 폴더 트리 패널

신호 설계
---------
folder_selected(Path)          폴더를 클릭했을 때 (스캔 없음 — 트리 선택 업데이트 전용)
spp_search_requested(Path)     "SPP 파일 검색" 버튼을 눌렀을 때 (SP 스캔 트리거)
search_requested(Path)         "SBS 파일 검색" 버튼을 눌렀을 때 (SD 스캔 트리거)
blender_search_requested(Path) "Blend 파일 검색" 버튼을 눌렀을 때 (Blender 스캔 트리거)
psd_search_requested(Path)     "PSD 파일 검색" 버튼을 눌렀을 때 (PSD 스캔 트리거)
favorite_file_requested(Path)  즐겨찾기 항목 클릭 시 해당 파일 표시 요청
render_requested(Path)         컨텍스트 메뉴 "썸네일 생성"
reset_hash_requested(Path)     컨텍스트 메뉴 "해시 초기화"
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDir, QModelIndex, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QFileSystemModel, QFrame, QLabel, QListWidget,
    QListWidgetItem, QPushButton, QTreeView, QVBoxLayout, QWidget, QMenu,
)

from utils.file_ops import open_in_explorer


class FolderTreePanel(QWidget):
    folder_selected          = Signal(object)
    workspace_changed        = Signal(object)
    spp_search_requested     = Signal(object)
    search_requested         = Signal(object)
    blender_search_requested = Signal(object)
    psd_search_requested     = Signal(object)
    jpg_search_requested     = Signal(object)
    fbx_search_requested     = Signal(object)
    hip_search_requested     = Signal(object)
    all_search_requested     = Signal(object)
    favorite_file_requested  = Signal(object)   # Path
    render_requested         = Signal(object)
    reset_hash_requested     = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._root:                Path | None = None
        self._selected_path:       Path | None = None
        self._pending_expand:      Path | None = None
        self._dir_loaded_connected: bool       = False
        self._setup_ui()

    def _setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        # ── 즐겨찾기 섹션 ─────────────────────────
        self._fav_section = QWidget()
        fav_layout = QVBoxLayout(self._fav_section)
        fav_layout.setContentsMargins(4, 2, 4, 2)
        fav_layout.setSpacing(2)

        self._fav_header = QLabel("★ 즐겨찾기")
        self._fav_header.setObjectName("dim")
        self._fav_header.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fav_header.mousePressEvent = lambda _: self._toggle_fav_list()
        fav_layout.addWidget(self._fav_header)

        self._fav_list = QListWidget()
        self._fav_list.setMaximumHeight(140)
        self._fav_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._fav_list.itemClicked.connect(self._on_fav_item_clicked)
        fav_layout.addWidget(self._fav_list)

        # 구분선
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setObjectName("dim")
        fav_layout.addWidget(line)

        layout.addWidget(self._fav_section)

        # ── 폴더 레이블 ───────────────────────────
        title = QLabel("폴더")
        title.setObjectName("dim")
        layout.addWidget(title)

        # ── 폴더 트리 ─────────────────────────────
        self._model = QFileSystemModel()
        self._model.setFilter(QDir.Filter.Dirs | QDir.Filter.NoDotAndDotDot)

        self._tree = QTreeView()
        self._tree.setModel(self._model)
        self._tree.setHeaderHidden(True)
        for col in range(1, self._model.columnCount()):
            self._tree.setColumnHidden(col, True)
        self._tree.setAnimated(True)
        self._tree.setIndentation(16)
        self._tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._tree.customContextMenuRequested.connect(self._show_context_menu)
        self._tree.clicked.connect(self._on_clicked)
        layout.addWidget(self._tree, stretch=1)

        # ── SPP 파일 검색 버튼 ───────────────────
        self._btn_spp_search = QPushButton("🎨 SPP 파일 검색")
        self._btn_spp_search.setEnabled(False)
        self._btn_spp_search.setToolTip("선택한 폴더에서 Substance Painter(.spp) 파일을 검색합니다.")
        self._btn_spp_search.clicked.connect(self._on_spp_search)
        layout.addWidget(self._btn_spp_search)

        # ── SBS 파일 검색 버튼 ────────────────────
        self._btn_search = QPushButton("🔍 SBS 파일 검색")
        self._btn_search.setEnabled(False)
        self._btn_search.setToolTip("선택한 폴더에서 Substance Designer(.sbs) 파일을 검색합니다.")
        self._btn_search.clicked.connect(self._on_search)
        layout.addWidget(self._btn_search)

        # ── Blend 파일 검색 버튼 ─────────────────
        self._btn_blender_search = QPushButton("🟠 Blend 파일 검색")
        self._btn_blender_search.setEnabled(False)
        self._btn_blender_search.setToolTip("선택한 폴더에서 Blender(.blend) 파일을 검색합니다.")
        self._btn_blender_search.clicked.connect(self._on_blender_search)
        layout.addWidget(self._btn_blender_search)

        # ── PSD 파일 검색 버튼 ────────────────────
        self._btn_psd_search = QPushButton("🟣 PSD 파일 검색")
        self._btn_psd_search.setEnabled(False)
        self._btn_psd_search.setToolTip("선택한 폴더에서 Photoshop(.psd) 파일을 검색합니다.")
        self._btn_psd_search.clicked.connect(self._on_psd_search)
        layout.addWidget(self._btn_psd_search)

        # ── JPG 파일 검색 버튼 ────────────────────
        self._btn_jpg_search = QPushButton("🟡 JPG 파일 검색")
        self._btn_jpg_search.setEnabled(False)
        self._btn_jpg_search.setToolTip("선택한 폴더에서 JPEG(.jpg/.jpeg) 파일을 검색합니다.")
        self._btn_jpg_search.clicked.connect(self._on_jpg_search)
        layout.addWidget(self._btn_jpg_search)

        # ── FBX 파일 검색 버튼 ────────────────────
        self._btn_fbx_search = QPushButton("🟦 FBX 파일 검색")
        self._btn_fbx_search.setEnabled(False)
        self._btn_fbx_search.setToolTip("선택한 폴더에서 FBX(.fbx) 파일을 검색합니다.")
        self._btn_fbx_search.clicked.connect(self._on_fbx_search)
        layout.addWidget(self._btn_fbx_search)

        # ── HIP 파일 검색 버튼 ────────────────────
        self._btn_hip_search = QPushButton("🟥 HIP 파일 검색")
        self._btn_hip_search.setEnabled(False)
        self._btn_hip_search.setToolTip("선택한 폴더에서 Houdini(.hip/.hipnc/.hiplc) 파일을 검색합니다.")
        self._btn_hip_search.clicked.connect(self._on_hip_search)
        layout.addWidget(self._btn_hip_search)

        # ── 구분선 ────────────────────────────────
        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setObjectName("dim")
        layout.addWidget(sep)

        # ── 전체 파일 검색 버튼 ───────────────────
        self._btn_all_search = QPushButton("🔎 전체 파일 검색")
        self._btn_all_search.setEnabled(False)
        self._btn_all_search.setToolTip(
            "선택한 폴더에서 모든 파일 타입(SPP·SBS·BLEND·PSD·JPG·FBX·HIP)을\n"
            "순차 탐색하고 썸네일을 일괄 생성합니다."
        )
        self._btn_all_search.clicked.connect(self._on_all_search)
        layout.addWidget(self._btn_all_search)

        # ── 작업 폴더 변경 버튼 ───────────────────
        btn_pick = QPushButton("작업 폴더 변경…")
        btn_pick.setObjectName("secondary")
        btn_pick.clicked.connect(self._pick_folder)
        layout.addWidget(btn_pick)

        # 즐겨찾기 초기 로드
        self.refresh_favorites()

    # ── 즐겨찾기 ──────────────────────────────────

    def refresh_favorites(self) -> None:
        """즐겨찾기 목록을 다시 불러와 표시합니다."""
        from core.favorites import load_favorites
        self._fav_list.clear()
        favs = sorted(load_favorites())
        for path_str in favs:
            p = Path(path_str)
            item = QListWidgetItem(f"  {p.stem}")
            item.setToolTip(path_str)
            item.setData(Qt.ItemDataRole.UserRole, p)
            self._fav_list.addItem(item)

        count = self._fav_list.count()
        self._fav_header.setText(f"★ 즐겨찾기 ({count})" if count else "★ 즐겨찾기")
        self._fav_section.setVisible(True)

    def _toggle_fav_list(self) -> None:
        self._fav_list.setVisible(not self._fav_list.isVisible())

    def _on_fav_item_clicked(self, item: QListWidgetItem) -> None:
        path = item.data(Qt.ItemDataRole.UserRole)
        if path and isinstance(path, Path):
            self.favorite_file_requested.emit(path)

    # ── 공개 API ──────────────────────────────────

    def set_root(self, root: Path) -> None:
        self._root = root
        self._selected_path = root
        self._pending_expand = root

        drive = Path(root.anchor)

        if self._dir_loaded_connected:
            self._model.directoryLoaded.disconnect(self._on_dir_loaded)
        self._model.directoryLoaded.connect(self._on_dir_loaded)
        self._dir_loaded_connected = True

        self._model.setRootPath(str(drive))
        self._tree.setRootIndex(self._model.index(str(drive)))
        self._btn_search.setEnabled(True)
        self._btn_spp_search.setEnabled(True)
        self._btn_blender_search.setEnabled(True)
        self._btn_psd_search.setEnabled(True)
        self._btn_jpg_search.setEnabled(True)
        self._btn_fbx_search.setEnabled(True)
        self._btn_hip_search.setEnabled(True)
        self._btn_all_search.setEnabled(True)

    def _on_dir_loaded(self, loaded_path: str) -> None:
        if self._pending_expand is None:
            return
        pending = self._pending_expand
        loaded  = Path(loaded_path)

        try:
            pending.relative_to(loaded)
        except ValueError:
            return

        for p in reversed(list(pending.parents)):
            idx = self._model.index(str(p))
            if idx.isValid():
                self._tree.expand(idx)

        target = self._model.index(str(pending))
        if target.isValid():
            self._tree.scrollTo(target, QAbstractItemView.ScrollHint.EnsureVisible)
            self._tree.setCurrentIndex(target)
            self._pending_expand = None
            if self._dir_loaded_connected:
                self._model.directoryLoaded.disconnect(self._on_dir_loaded)
                self._dir_loaded_connected = False

    # ── 내부 ──────────────────────────────────────

    def _on_clicked(self, index: QModelIndex) -> None:
        path = Path(self._model.filePath(index))
        self._selected_path = path
        self._btn_search.setEnabled(True)
        self._btn_spp_search.setEnabled(True)
        self._btn_blender_search.setEnabled(True)
        self._btn_psd_search.setEnabled(True)
        self._btn_jpg_search.setEnabled(True)
        self._btn_fbx_search.setEnabled(True)
        self._btn_hip_search.setEnabled(True)
        self._btn_all_search.setEnabled(True)
        self.folder_selected.emit(path)

    def _on_spp_search(self) -> None:
        target = self._selected_path or self._root
        if target:
            self.spp_search_requested.emit(target)

    def _on_search(self) -> None:
        target = self._selected_path or self._root
        if target:
            self.search_requested.emit(target)

    def _on_blender_search(self) -> None:
        """'Blend 파일 검색' 버튼: 현재 선택된 폴더에서 Blender 스캔 요청."""
        target = self._selected_path or self._root
        if target:
            self.blender_search_requested.emit(target)

    def _on_psd_search(self) -> None:
        """'PSD 파일 검색' 버튼: 현재 선택된 폴더에서 PSD 스캔 요청."""
        target = self._selected_path or self._root
        if target:
            self.psd_search_requested.emit(target)

    def _on_jpg_search(self) -> None:
        """'JPG 파일 검색' 버튼: 현재 선택된 폴더에서 JPG 스캔 요청."""
        target = self._selected_path or self._root
        if target:
            self.jpg_search_requested.emit(target)

    def _on_fbx_search(self) -> None:
        """'FBX 파일 검색' 버튼: 현재 선택된 폴더에서 FBX 스캔 요청."""
        target = self._selected_path or self._root
        if target:
            self.fbx_search_requested.emit(target)

    def _on_hip_search(self) -> None:
        """'HIP 파일 검색' 버튼: 현재 선택된 폴더에서 HIP 스캔 요청."""
        target = self._selected_path or self._root
        if target:
            self.hip_search_requested.emit(target)

    def _on_all_search(self) -> None:
        """'전체 파일 검색' 버튼: 모든 파일 타입 순차 스캔 + 썸네일 생성 요청."""
        target = self._selected_path or self._root
        if target:
            self.all_search_requested.emit(target)

    def _pick_folder(self) -> None:
        from utils.file_ops import pick_directory
        folder = pick_directory(self, "작업 폴더 선택")
        if folder:
            path = Path(folder)
            self.set_root(path)
            self.workspace_changed.emit(path)

    def _show_context_menu(self, pos) -> None:
        index = self._tree.indexAt(pos)
        if not index.isValid():
            return
        path = Path(self._model.filePath(index))

        menu = QMenu(self)
        act_spp_search     = menu.addAction("SPP 파일 검색 (Painter)")
        act_search         = menu.addAction("SBS 파일 검색 (Designer)")
        act_blender_search = menu.addAction("Blend 파일 검색 (Blender)")
        act_psd_search     = menu.addAction("PSD 파일 검색 (Photoshop)")
        act_jpg_search     = menu.addAction("JPG 파일 검색 (JPEG)")
        act_fbx_search     = menu.addAction("FBX 파일 검색 (Blender Import)")
        act_hip_search     = menu.addAction("HIP 파일 검색 (Houdini)")
        menu.addSeparator()
        act_all_search     = menu.addAction("🔎 전체 파일 검색 (모든 타입)")
        act_explorer       = menu.addAction("탐색기에서 열기")
        menu.addSeparator()
        act_render         = menu.addAction("이 폴더의 썸네일 생성")
        act_reset          = menu.addAction("해시 초기화 (전체 재렌더링)")

        chosen = menu.exec(self._tree.viewport().mapToGlobal(pos))
        if chosen == act_spp_search:
            self._selected_path = path
            self.spp_search_requested.emit(path)
        elif chosen == act_search:
            self._selected_path = path
            self.search_requested.emit(path)
        elif chosen == act_blender_search:
            self._selected_path = path
            self.blender_search_requested.emit(path)
        elif chosen == act_psd_search:
            self._selected_path = path
            self.psd_search_requested.emit(path)
        elif chosen == act_jpg_search:
            self._selected_path = path
            self.jpg_search_requested.emit(path)
        elif chosen == act_fbx_search:
            self._selected_path = path
            self.fbx_search_requested.emit(path)
        elif chosen == act_hip_search:
            self._selected_path = path
            self.hip_search_requested.emit(path)
        elif chosen == act_all_search:
            self._selected_path = path
            self.all_search_requested.emit(path)
        elif chosen == act_explorer:
            open_in_explorer(path)
        elif chosen == act_render:
            self.render_requested.emit(path)
        elif chosen == act_reset:
            self.reset_hash_requested.emit(path)
