"""
ui/main_window.py — 메인 윈도우
좌측: 폴더 트리 / 우측: 썸네일 그리드
모드: 폴더 트리의 검색 버튼으로 전환 (형식별 정보는 ui/asset_modes.py)
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import replace
from functools import partial
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QProgressBar, QRadioButton, QSlider, QSplitter,
    QStatusBar, QToolBar, QVBoxLayout,
)

from core.asset_info import select_targets
from core.batch_runner import BatchRunner
from core.blend_batch_runner import BlendBatchRunner
from core.blender_finder import find_blender
from core.config import AppConfig, load_config, save_config
from core.fbx_batch_runner import FBXThumbnailWorker
from core.hasher import delete_hashes_in_folder, delete_sp_previews_in_folder
from core.hip_batch_runner import HIPThumbnailWorker
from core.houdini_finder import find_houdini
from core.jpg_batch_runner import JPGThumbnailWorker
from core.psd_batch_runner import PSDThumbnailWorker
from core.scanner import SBSFileInfo
from core.sd_finder import SDToolPaths, find_sd_paths
from core.sidecar import preview_path_for
from core.version import APP_VERSION
from core.sp_batch_runner import SPBatchRunner, SPBatchSummary
from core.sp_finder import SPToolPaths, find_sp_paths
from core.sp_scanner import SPPFileInfo
from core.tagger import collect_tag_counts, files_for_tag, files_for_tags
from core.updater import UpdaterError, upgrade_sbs
from ui.asset_modes import ALL_COLOR, ALL_LABEL, ALL_MODE, MODES, mode_for_path
from ui.folder_tree_panel import FolderTreePanel
from ui.progress_dialog import ProgressDialog
from ui.scan_worker import ScanWorker
from ui.settings_dialog import SettingsDialog
from ui.summary_dialog import SummaryDialog
from ui.thumbnail_grid_panel import ThumbnailGridPanel
from utils.file_ops import copy_to_clipboard, open_in_explorer, pick_directory
from utils.report import save_failed_txt, save_report_json
from utils.theme import apply_theme


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._cfg:      AppConfig          = load_config()
        self._sd_paths: SDToolPaths | None = None
        self._sp_paths: SPToolPaths | None = None
        self._infos:    list               = []          # SBSFileInfo | SPPFileInfo
        self._runner                       = None        # BatchRunner | SPBatchRunner
        self._progress: ProgressDialog | None = None
        self._workspace:      Path | None  = None
        self._current_root:   Path | None  = None
        self._active_tag:     str | None   = None
        self._tag_map:        dict[Path, list[str]] = {}   # 스캔 때 읽은 태그
        self._mode:           str          = "SD"        # ui.asset_modes.MODES 의 키 또는 ALL_MODE
        self._last_clicked_info             = None        # 마지막 단일 클릭 카드
        self._min_rating:     int          = 0            # 별점 필터 (0 = 전체)
        self._sort_key:       str          = "name"       # "name" | "date" | "size"
        self._sort_asc:       bool         = True         # True = 오름차순

        self._setup_ui()
        apply_theme(self._cfg.theme)
        self._init_sd_paths()
        self._init_sp_paths()
        self._restore_workspace()

    # ── UI 구성 ───────────────────────────────────
    def _setup_ui(self) -> None:
        self.setWindowTitle(f"Asset Library Tool v{APP_VERSION}")
        self.resize(1200, 750)

        self._build_menubar()
        self._build_toolbar()

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self._folder_tree = FolderTreePanel()
        self._folder_tree.setMinimumWidth(180)
        self._folder_tree.setMaximumWidth(320)
        self._folder_tree.folder_selected.connect(self._on_folder_selected)
        self._folder_tree.workspace_changed.connect(self._load_workspace)
        self._folder_tree.spp_search_requested.connect(partial(self._on_type_search_requested, "SP"))
        self._folder_tree.search_requested.connect(partial(self._on_type_search_requested, "SD"))
        self._folder_tree.blender_search_requested.connect(partial(self._on_type_search_requested, "BLENDER"))
        self._folder_tree.psd_search_requested.connect(partial(self._on_type_search_requested, "PSD"))
        self._folder_tree.jpg_search_requested.connect(partial(self._on_type_search_requested, "JPG"))
        self._folder_tree.fbx_search_requested.connect(partial(self._on_type_search_requested, "FBX"))
        self._folder_tree.hip_search_requested.connect(partial(self._on_type_search_requested, "HIP"))
        self._folder_tree.all_search_requested.connect(self._on_all_search_requested)
        self._folder_tree.favorite_file_requested.connect(self._on_favorite_file_requested)
        self._folder_tree.render_requested.connect(self._start_batch)
        self._folder_tree.reset_hash_requested.connect(self._reset_hashes_in)
        splitter.addWidget(self._folder_tree)

        self._grid = ThumbnailGridPanel(card_size=self._cfg.card_size)
        self._grid.card_clicked.connect(self._on_card_clicked)
        self._grid.card_double_clicked.connect(self._on_card_double_clicked)
        self._grid.tag_selected.connect(self._on_tag_selected)
        self._grid.export_requested.connect(self._on_export_requested)
        self._grid.export_render_requested.connect(self._on_export_render_requested)
        self._grid.register_basecolor_requested.connect(self._on_register_basecolor)
        self._grid.pick_thumbnail_requested.connect(self._on_pick_thumbnail)
        self._grid.rating_changed.connect(self._on_rating_changed)
        self._grid.favorite_toggled.connect(self._on_favorite_toggled)
        splitter.addWidget(self._grid)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([220, 980])

        self.setCentralWidget(splitter)

        self._status = QStatusBar()
        self.setStatusBar(self._status)
        self._status_label = QLabel("")
        self._status.addWidget(self._status_label)

        # 오른쪽 하단: 썸네일 크기 슬라이더
        size_label = QLabel("썸네일 크기")
        size_label.setStyleSheet("color: gray; font-size: 11px;")
        self._size_slider = QSlider(Qt.Orientation.Horizontal)
        self._size_slider.setRange(96, 320)
        self._size_slider.setSingleStep(8)
        self._size_slider.setPageStep(32)
        self._size_slider.setValue(self._cfg.card_size)
        self._size_slider.setFixedWidth(140)
        self._size_slider.setToolTip(f"썸네일 크기: {self._cfg.card_size}px")
        self._size_slider.valueChanged.connect(self._on_card_size_changed)
        self._size_value_label = QLabel(f"{self._cfg.card_size}px")
        self._size_value_label.setStyleSheet("color: gray; font-size: 11px;")
        self._size_value_label.setFixedWidth(40)
        self._status.addPermanentWidget(size_label)
        self._status.addPermanentWidget(self._size_slider)
        self._status.addPermanentWidget(self._size_value_label)

    def _build_menubar(self) -> None:
        mb = self.menuBar()

        m_file = mb.addMenu("파일")
        act_open = QAction("작업 폴더 열기…", self)
        act_open.setShortcut(QKeySequence("Ctrl+O"))
        act_open.triggered.connect(self._pick_workspace)
        m_file.addAction(act_open)
        m_file.addSeparator()
        act_exit = QAction("종료", self)
        act_exit.triggered.connect(self.close)
        m_file.addAction(act_exit)

        m_view = mb.addMenu("보기")
        act_refresh = QAction("새로 고침", self)
        act_refresh.setShortcut(QKeySequence("F5"))
        act_refresh.triggered.connect(self._refresh)
        m_view.addAction(act_refresh)

        m_settings = mb.addMenu("설정")
        act_prefs = QAction("환경 설정…", self)
        act_prefs.setShortcut(QKeySequence("Ctrl+,"))
        act_prefs.triggered.connect(self._open_settings)
        m_settings.addAction(act_prefs)

    def _build_toolbar(self) -> None:
        tb = QToolBar("도구")
        tb.setMovable(False)
        self.addToolBar(tb)

        # F5 는 메뉴 액션에만 지정 (중복 지정하면 Qt 가 모호한 단축키로 무시함)
        act_refresh = QAction("🔄 새로 고침", self)
        act_refresh.triggered.connect(self._refresh)
        tb.addAction(act_refresh)

        act_folder = QAction("📁 폴더 열기", self)
        act_folder.triggered.connect(self._pick_workspace)
        tb.addAction(act_folder)

        tb.addSeparator()

        self._act_batch = QAction("▶ 썸네일 생성", self)
        self._act_batch.setShortcut(QKeySequence("Ctrl+G"))
        self._act_batch.triggered.connect(lambda: self._start_batch(self._current_root or self._workspace))
        tb.addAction(self._act_batch)

        tb.addSeparator()

        # 모드 표시 레이블
        self._mode_label = QLabel("[ SD 모드 ]")
        self._mode_label.setStyleSheet("color: #4fc3f7; font-weight: bold; padding: 0 6px;")
        tb.addWidget(self._mode_label)

        tb.addSeparator()

        self._search = QLineEdit()
        self._search.setPlaceholderText("파일명 검색…")
        self._search.setFixedWidth(200)
        self._search.textChanged.connect(self._filter_grid)
        tb.addWidget(self._search)

        tb.addSeparator()

        act_settings = QAction("⚙ 설정", self)
        act_settings.triggered.connect(self._open_settings)
        tb.addAction(act_settings)

        self._act_fav = QAction("☆ 즐겨찾기", self)
        self._act_fav.setToolTip(
            "마지막으로 클릭한 파일을 즐겨찾기에 등록/해제합니다.\n"
            "선택 없으면 즐겨찾기 패널로 스크롤합니다."
        )
        self._act_fav.triggered.connect(self._toggle_favorite_toolbar)
        tb.addAction(self._act_fav)

        act_reset_hash = QAction("🗑 해시 초기화", self)
        act_reset_hash.setToolTip("SHA-256 해시 파일을 삭제해 모든 파일을 '변경됨'으로 초기화합니다.")
        act_reset_hash.triggered.connect(self._reset_hashes_toolbar)
        tb.addAction(act_reset_hash)

        act_delete_textures = QAction("🗑 텍스처 삭제", self)
        act_delete_textures.setToolTip(
            "선택한 파일의 Textures 폴더를 삭제합니다.\n"
            "선택 없으면 현재 폴더 전체 대상."
        )
        act_delete_textures.triggered.connect(self._delete_textures_toolbar)
        tb.addAction(act_delete_textures)

        tb.addSeparator()

        self._sort_key_combo = QComboBox()
        self._sort_key_combo.addItems(["이름", "날짜", "크기"])
        self._sort_key_combo.setFixedWidth(68)
        self._sort_key_combo.setToolTip("정렬 기준")
        self._sort_key_combo.currentIndexChanged.connect(self._on_sort_key_changed)
        tb.addWidget(self._sort_key_combo)

        self._sort_dir_combo = QComboBox()
        self._sort_dir_combo.addItems(["오름차순", "내림차순"])
        self._sort_dir_combo.setFixedWidth(80)
        self._sort_dir_combo.setToolTip("정렬 방향")
        self._sort_dir_combo.currentIndexChanged.connect(self._on_sort_dir_changed)
        tb.addWidget(self._sort_dir_combo)

    # ── 초기화 ────────────────────────────────────
    def _init_sd_paths(self) -> None:
        self._sd_paths = find_sd_paths(self._cfg.sd_install_path)
        if not self._sd_paths:
            QMessageBox.warning(
                self, "Substance Designer 없음",
                "Substance Designer를 자동으로 찾을 수 없습니다.\n"
                "설정 > 환경 설정에서 SD 경로를 직접 지정해주세요.",
            )

    def _init_sp_paths(self) -> None:
        self._sp_paths = find_sp_paths(self._cfg.sp_install_path)

    def _restore_workspace(self) -> None:
        if self._cfg.last_workspace:
            p = Path(self._cfg.last_workspace)
            if p.exists():
                self._workspace     = p
                self._current_root  = p
                self._folder_tree.set_root(p)

    # ── 모드 전환 ─────────────────────────────────
    def _set_mode(self, mode: str) -> None:
        """모드를 전환하고 툴바 레이블을 갱신합니다."""
        self._mode = mode
        label = ALL_LABEL if mode == ALL_MODE else mode
        color = ALL_COLOR if mode == ALL_MODE else MODES[mode].color
        self._mode_label.setText(f"[ {label} 모드 ]")
        self._mode_label.setStyleSheet(f"color: {color}; font-weight: bold; padding: 0 6px;")

    # ── 작업 폴더 ─────────────────────────────────
    def _pick_workspace(self) -> None:
        folder = pick_directory(self, "작업 폴더 선택")
        if folder:
            self._load_workspace(Path(folder))

    def _load_workspace(self, root: Path) -> None:
        self._workspace    = root
        self._current_root = root
        self._infos        = []
        self._cfg.last_workspace = str(root)
        save_config(self._cfg)
        self._folder_tree.set_root(root)
        self._grid.set_files([])
        self._status_label.setText(str(root))

    def _on_folder_selected(self, folder: Path) -> None:
        self._current_root  = folder
        self._last_clicked_info = None
        self._infos         = []
        self._grid.set_files([])
        self._status_label.setText(str(folder))

    # ── 검색 ──────────────────────────────────────
    def _remember_first_workspace(self, folder: Path) -> None:
        """작업 폴더가 없을 때만 folder 를 작업 폴더로 등록 & 저장합니다."""
        if self._workspace is None:
            self._workspace = folder
            self._cfg.last_workspace = str(folder)
            save_config(self._cfg)

    def _on_type_search_requested(self, mode: str, folder: Path) -> None:
        self._set_mode(mode)
        self._current_root = folder
        self._remember_first_workspace(folder)
        self._scan_and_display(folder)

    def _on_all_search_requested(self, folder: Path) -> None:
        """모든 파일 타입을 스캔하여 그리드에 표시합니다 (썸네일 생성 없음)."""
        self._on_type_search_requested(ALL_MODE, folder)

    def _scan_and_display(self, root: Path) -> None:
        """현재 모드로 스캔한 결과를 그리드에 표시합니다."""
        modes = list(MODES) if self._mode == ALL_MODE else [self._mode]
        infos: list = []
        self._tag_map = {}
        for mode in modes:
            found, tag_map = self._run_scan(root, mode)
            infos.extend(found)
            self._tag_map.update(tag_map)

        self._infos = infos
        self._active_tag = None
        self._grid.set_tag_counts(collect_tag_counts(infos, self._tag_map))
        self._apply_filter(self._search.text())
        self._update_status()

    def _run_scan(self, root: Path, mode: str) -> tuple[list, dict]:
        """백그라운드에서 스캔하는 동안 진행 다이얼로그를 표시하고 (파일 목록, 태그)를 반환합니다."""
        ext = MODES[mode].file_type

        dlg = QDialog(self)
        dlg.setWindowTitle(f"{ext} 파일 스캔 중…")
        dlg.setMinimumWidth(420)
        dlg.setWindowFlags(
            Qt.WindowType.Dialog |
            Qt.WindowType.WindowTitleHint |
            Qt.WindowType.CustomizeWindowHint,
        )
        v = QVBoxLayout(dlg)
        v.setSpacing(12)
        v.setContentsMargins(16, 16, 16, 16)
        lbl = QLabel(f"{ext} 파일을 탐색하는 중입니다…")
        bar = QProgressBar()
        bar.setRange(0, 0)   # indeterminate (marquee)
        v.addWidget(lbl)
        v.addWidget(bar)

        worker = ScanWorker(root, mode, self._cfg, self)
        results: list = []

        def _on_progress(count: int, name: str) -> None:
            lbl.setText(f"{ext} 파일 {count}개 발견  |  {name}")

        def _on_tag_progress(count: int, total: int) -> None:
            lbl.setText(f"{ext} 태그 읽는 중 {count} / {total}")

        def _on_finished(found: list) -> None:
            results[:] = found
            dlg.accept()

        worker.progress.connect(_on_progress)
        worker.tag_progress.connect(_on_tag_progress)
        worker.finished.connect(_on_finished)
        worker.start()
        dlg.exec()
        worker.wait()
        tag_map = worker.tag_map
        worker.deleteLater()
        dlg.deleteLater()
        return results, tag_map

    # ── 공통 상태 표시 ────────────────────────────
    def _update_status(self) -> None:
        total     = len(self._infos)
        has_thumb = sum(1 for i in self._infos if i.has_thumbnail)
        changed   = sum(1 for i in self._infos if i.hash_changed)
        name = ALL_LABEL if self._mode == ALL_MODE else MODES[self._mode].file_type
        self._status_label.setText(
            f"[{name}] 총 {total}개  |  썸네일 있음: {has_thumb}개  |  변경 감지: {changed}개"
        )

    # ── 그리드 필터 ───────────────────────────────
    def _filter_grid(self, text: str) -> None:
        self._apply_filter(text)

    def _apply_filter(self, text: str) -> None:
        if self._active_tag is not None:
            if isinstance(self._active_tag, frozenset):
                filtered = files_for_tags(self._active_tag, self._infos, self._tag_map)
            else:
                filtered = files_for_tag(self._active_tag, self._infos, self._tag_map)
        elif text.strip():
            filtered = [i for i in self._infos if text.lower() in i.stem.lower()]
        else:
            filtered = list(self._infos)

        if self._min_rating > 0:
            filtered = [i for i in filtered if getattr(i, "rating", 0) >= self._min_rating]

        filtered = self._apply_sort(filtered)
        self._grid.set_files(filtered)
        self._update_rating_filter_label()

    def _on_tag_selected(self, tag: str | None) -> None:
        self._active_tag = tag
        self._apply_filter(self._search.text())

    # ── 정렬 ──────────────────────────────────────
    def _on_sort_key_changed(self, index: int) -> None:
        self._sort_key = ("name", "date", "size")[index]
        self._apply_filter(self._search.text())

    def _on_sort_dir_changed(self, index: int) -> None:
        self._sort_asc = (index == 0)
        self._apply_filter(self._search.text())

    def _apply_sort(self, infos: list) -> list:
        reverse = not self._sort_asc
        # 스캔 때 얻은 값을 사용 — 정렬할 때마다 모든 파일을 다시 조회하지 않음
        keys = {"date": lambda i: i.modified_at, "size": lambda i: i.file_size}
        _key = keys.get(self._sort_key, lambda i: i.stem.lower())
        return sorted(infos, key=_key, reverse=reverse)

    # ── 카드 이벤트 ───────────────────────────────
    def _on_card_clicked(self, info) -> None:
        self._last_clicked_info = info
        self._status_label.setText(str(info.sbs_path))

    def _on_card_double_clicked(self, info) -> None:
        """파일 형식에 맞는 앱으로 엽니다."""
        openers = {
            "SBS":   self._open_sbs_in_sd,
            "SPP":   self._open_spp_in_sp,
            "BLEND": self._open_blend_in_blender,
            "FBX":   self._show_in_explorer,
        }
        openers.get(info.file_type, self._open_default)(info)

    def _replace_info(self, updated) -> None:
        """갱신된 파일 정보를 목록·마지막 클릭 카드·그리드에 반영합니다."""
        path = updated.sbs_path
        for i, item in enumerate(self._infos):
            if item.sbs_path == path:
                self._infos[i] = updated
                break
        if self._last_clicked_info and self._last_clicked_info.sbs_path == path:
            self._last_clicked_info = updated
        self._grid.refresh_card(updated)

    def _open_sbs_in_sd(self, info: SBSFileInfo) -> None:
        if self._sd_paths and self._sd_paths.sbsupdater.exists():
            self._status_label.setText(f"버전 업그레이드 중… {info.sbs_path.name}")
            try:
                upgrade_sbs(self._sd_paths.sbsupdater, info.sbs_path)
            except UpdaterError:
                pass
        self._status_label.setText(str(info.sbs_path))
        if self._sd_paths and self._sd_paths.sd_app.exists():
            subprocess.Popen([str(self._sd_paths.sd_app), str(info.sbs_path)])
        else:
            open_in_explorer(info.sbs_path.parent)

    def _open_spp_in_sp(self, info: SPPFileInfo) -> None:
        self._status_label.setText(str(info.spp_path))
        if self._sp_paths and self._sp_paths.has_app():
            subprocess.Popen([str(self._sp_paths.sp_app), str(info.spp_path)])
        else:
            open_in_explorer(info.spp_path.parent)

    def _open_blend_in_blender(self, info) -> None:
        self._status_label.setText(str(info.sbs_path))
        blender_exe = self._find_blender()
        if blender_exe:
            subprocess.Popen([str(blender_exe), str(info.sbs_path)])
        else:
            open_in_explorer(info.sbs_path.parent)

    def _open_default(self, info) -> None:
        """시스템 기본 앱(Photoshop, Houdini 등)으로 엽니다."""
        self._status_label.setText(str(info.sbs_path))
        try:
            os.startfile(str(info.sbs_path))
        except Exception:
            open_in_explorer(info.sbs_path.parent)

    def _show_in_explorer(self, info) -> None:
        self._status_label.setText(str(info.sbs_path))
        open_in_explorer(info.sbs_path)

    def _find_blender(self) -> Path | None:
        exe = find_blender(self._cfg.blender_path)
        return exe if exe and exe.exists() else None

    def _find_houdini(self) -> Path | None:
        exe = find_houdini(self._cfg.houdini_path)
        return exe if exe and exe.exists() else None

    def _checked_targets(self, triggered) -> list:
        checked = self._grid.get_checked_infos()
        checked_paths = {i.sbs_path for i in checked}
        if triggered.sbs_path in checked_paths and len(checked) > 1:
            return checked
        return [triggered]

    # ── 텍스처 해상도 선택 다이얼로그 ───────────────
    def _pick_export_resolution(self, default_res: int = 512) -> int | None:
        """텍스처 내보내기 해상도 선택 팝업. 취소 시 None 반환."""
        dlg = QDialog(self)
        dlg.setWindowTitle("텍스처 해상도 선택")
        dlg.setFixedWidth(260)
        dlg.setStyleSheet("""
            QRadioButton {
                spacing: 12px;
                font-size: 13px;
                padding: 5px 4px;
                color: #d4d4d4;
            }
            QRadioButton::indicator {
                width: 15px;
                height: 15px;
                border-radius: 8px;
                border: 2px solid #6e6e6e;
                background-color: #2d2d30;
            }
            QRadioButton::indicator:hover {
                border-color: #1a86d4;
                background-color: #3c3c3f;
            }
            QRadioButton::indicator:checked {
                border: 5px solid #007acc;
                background-color: #ffffff;
                border-radius: 8px;
            }
        """)

        layout = QVBoxLayout(dlg)
        layout.setSpacing(4)
        layout.setContentsMargins(16, 12, 16, 12)
        layout.addWidget(QLabel("내보낼 텍스처 해상도를 선택하세요:"))
        layout.addSpacing(4)

        _RESOLUTIONS = [256, 512, 1024, 2048, 4096]
        radio_btns: list[QRadioButton] = []
        for r in _RESOLUTIONS:
            rb = QRadioButton(f"{r} × {r}")
            rb.setChecked(r == default_res)
            radio_btns.append(rb)
            layout.addWidget(rb)

        if not any(rb.isChecked() for rb in radio_btns):
            radio_btns[1].setChecked(True)   # 기본값 512

        layout.addSpacing(4)
        bb = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        layout.addWidget(bb)

        if dlg.exec() != QDialog.DialogCode.Accepted:
            return None
        for i, rb in enumerate(radio_btns):
            if rb.isChecked():
                return _RESOLUTIONS[i]
        return default_res

    # ── SD: 텍스처 내보내기 ───────────────────────
    def _ensure_sbsar(self, info: SBSFileInfo) -> Path:
        """SBSAR 경로를 반환합니다. 없으면 컴파일합니다 (실패 시 CookerError)."""
        from core.cooker import cook_to_sbsar, resolve_sbsar_output_dir

        if info.has_sbsar:
            return info.sbsar_path
        self._status_label.setText(f"SBSAR 컴파일 중… {info.stem}")
        QApplication.processEvents()
        cook_dir = resolve_sbsar_output_dir(
            info.sbs_path, self._cfg.sbsar_output_mode, self._cfg.sbsar_custom_output,
        )
        return cook_to_sbsar(self._sd_paths.sbscooker, info.sbs_path, cook_dir)

    def _on_export_requested(self, info: SBSFileInfo) -> None:
        from core.cooker import CookerError
        from core.renderer import export_all_textures

        if not self._sd_paths:
            QMessageBox.warning(self, "오류", "SD 경로가 설정되지 않았습니다.")
            return

        resolution = self._pick_export_resolution(self._cfg.thumbnail_resolution)
        if resolution is None:
            return

        targets = self._checked_targets(info)

        if len(targets) > 1:
            ok, fail = 0, 0
            for target in targets:
                try:
                    sbsar_path = self._ensure_sbsar(target)
                    output_dir = target.sbs_path.parent / "Textures"
                    self._status_label.setText(f"내보내는 중… {target.stem}")
                    QApplication.processEvents()
                    export_all_textures(
                        sbsrender  = self._sd_paths.sbsrender,
                        sbsar_path = sbsar_path,
                        output_dir = output_dir,
                        resolution = resolution,
                    )
                    ok += 1
                except Exception:
                    fail += 1
            self._grid.clear_checks()
            self._status_label.setText("")
            QMessageBox.information(
                self, "내보내기 완료",
                f"{ok}개 성공, {fail}개 실패\n각 SBS 파일 옆 Textures/ 폴더에 저장되었습니다.",
            )
            return

        target = targets[0]
        try:
            sbsar_path = self._ensure_sbsar(target)
        except CookerError as exc:
            QMessageBox.critical(self, "컴파일 실패", str(exc))
            self._status_label.setText("")
            return

        default_dir = str(sbsar_path.parent / f"{target.stem}_textures")
        chosen = pick_directory(self, "텍스처 내보낼 폴더 선택", default_dir)
        if not chosen:
            self._status_label.setText("")
            return

        output_dir = Path(chosen)
        self._status_label.setText(f"텍스처 내보내는 중… {target.stem}")
        QApplication.processEvents()
        try:
            files = export_all_textures(
                sbsrender  = self._sd_paths.sbsrender,
                sbsar_path = sbsar_path,
                output_dir = output_dir,
                resolution = resolution,
            )
        except Exception as exc:
            QMessageBox.critical(self, "내보내기 실패", str(exc))
            self._status_label.setText("")
            return

        self._status_label.setText(str(target.sbs_path))
        open_in_explorer(output_dir)
        QMessageBox.information(
            self, "내보내기 완료",
            f"{len(files)}개 텍스처를 내보냈습니다.  ({resolution}×{resolution})\n{output_dir}",
        )

    # ── SD: 텍스처 내보내기 + Blender 썸네일 생성 ─
    def _on_export_render_requested(self, info) -> None:
        """모든 텍스처를 Textures/ 폴더에 내보낸 뒤 Blender로 썸네일을 렌더링합니다."""
        if not self._sd_paths:
            QMessageBox.warning(self, "오류", "SD 경로가 설정되지 않았습니다.")
            return

        self._run_for_targets(info, self._export_render_one, "텍스처 내보내기+렌더 완료", "실패")

    def _run_for_targets(self, info, action, done_label: str, error_title: str) -> None:
        """
        info(또는 체크된 카드 전체)에 action 을 실행하고 결과를 안내합니다.
        action(target) 은 성공 시 None, 실패 시 오류 메시지를 반환해야 합니다.
        """
        targets = self._checked_targets(info)
        multi   = len(targets) > 1
        errors: list[str] = []

        for target in targets:
            err = action(target)
            if err is None:
                continue
            if multi:
                errors.append(f"• {target.stem}: {err}")
                self._status_label.setText(f"실패 (스킵): {target.stem}")
                QApplication.processEvents()
            else:
                QMessageBox.critical(self, error_title, err)

        if multi:
            self._grid.clear_checks()
            ok = len(targets) - len(errors)
            self._status_label.setText(f"{done_label}: {ok}개 성공, {len(errors)}개 실패")
            if errors:
                QMessageBox.warning(
                    self, "일부 파일 실패",
                    f"{len(errors)}개 파일에서 오류가 발생했습니다:\n\n" + "\n".join(errors),
                )

    def _export_render_one(self, info: SBSFileInfo) -> str | None:
        """
        1. SBSAR 컴파일
        2. 모든 텍스처 → {sbs_path.parent}/Textures/ 내보내기
        3. Textures/ 폴더를 소스로 Blender PBR Sphere 썸네일 렌더링
        성공 시 None, 실패 시 오류 메시지 반환.
        """
        from core.cooker import CookerError
        from core.renderer import RendererError, export_all_textures, render_thumbnail

        # ── 1. SBSAR 컴파일 ───────────────────────────
        try:
            sbsar_path = self._ensure_sbsar(info)
        except CookerError as exc:
            return f"컴파일 실패: {exc}"

        # ── 2. 모든 텍스처 → Textures/ 폴더 내보내기 ─
        textures_dir = info.sbs_path.parent / "Textures"
        textures_dir.mkdir(exist_ok=True)
        self._status_label.setText(f"텍스처 내보내는 중… {info.stem}")
        QApplication.processEvents()
        try:
            export_all_textures(
                sbsrender  = self._sd_paths.sbsrender,
                sbsar_path = sbsar_path,
                output_dir = textures_dir,
                resolution = self._cfg.thumbnail_resolution,
                timeout    = self._cfg.render_timeout,
            )
        except RendererError as exc:
            return f"텍스처 내보내기 실패: {exc}"

        # ── 3. Blender PBR Sphere 썸네일 렌더링 ───────
        blender_exe = self._find_blender()
        thumb_path  = preview_path_for(info.sbs_path)
        self._status_label.setText(f"Blender 렌더링 중… {info.stem}")
        QApplication.processEvents()
        try:
            render_thumbnail(
                sbsrender    = self._sd_paths.sbsrender,
                sbsar_path   = sbsar_path,
                output_path  = thumb_path,
                resolution   = self._cfg.thumbnail_resolution,
                blender      = blender_exe,
                timeout      = self._cfg.render_timeout,
                textures_dir = textures_dir,
            )
        except RendererError as exc:
            return f"렌더링 실패: {exc}"

        # ── 4. 카드 즉시 갱신 ────────────────────────
        self._replace_info(replace(info, thumbnail_path=thumb_path, sbsar_path=sbsar_path))
        self._status_label.setText(f"썸네일 생성 완료: {info.stem}")
        return None

    # ── SD: BaseColor 썸네일 등록 ─────────────────
    def _on_register_basecolor(self, info) -> None:
        if not self._sd_paths:
            QMessageBox.warning(self, "오류", "SD 경로가 설정되지 않았습니다.")
            return
        self._run_for_targets(info, self._register_basecolor_one, "썸네일 등록 완료", "추출 실패")

    def _register_basecolor_one(self, info: SBSFileInfo) -> str | None:
        """BaseColor 추출을 시도합니다. 성공 시 None, 실패 시 오류 메시지를 반환합니다."""
        from core.cooker import CookerError
        from core.renderer import render_thumbnail

        try:
            sbsar_path = self._ensure_sbsar(info)
        except CookerError as exc:
            return f"컴파일 실패: {exc}"

        thumb_path = info.thumbnail_path or preview_path_for(info.sbs_path)
        self._status_label.setText(f"BaseColor 추출 중… {info.stem}")
        QApplication.processEvents()
        try:
            render_thumbnail(
                sbsrender  = self._sd_paths.sbsrender,
                sbsar_path = sbsar_path,
                output_path= thumb_path,
                resolution = self._cfg.thumbnail_resolution,
                timeout    = self._cfg.render_timeout,
            )
        except Exception as exc:
            return f"추출 실패: {exc}"

        self._replace_info(replace(info, thumbnail_path=thumb_path, sbsar_path=sbsar_path))
        return None

    # ── 공통: 이미지 파일로 썸네일 등록 ──────────
    def _on_pick_thumbnail(self, info) -> None:
        from core.renderer import RendererError, make_thumbnail_from_texture
        from PySide6.QtWidgets import QFileDialog

        image_filter = (
            "이미지 파일 (*.png *.jpg *.jpeg *.tga *.tif *.tiff *.bmp *.exr);;"
            "모든 파일 (*)"
        )
        src, _ = QFileDialog.getOpenFileName(
            self, "썸네일로 사용할 이미지 선택",
            str(info.sbs_path.parent), image_filter,
        )
        if not src:
            return

        thumb_path = info.thumbnail_path or preview_path_for(info.sbs_path)
        self._status_label.setText(f"썸네일 등록 중… {info.stem}")
        QApplication.processEvents()
        try:
            make_thumbnail_from_texture(
                src         = Path(src),
                output_path = thumb_path,
                resolution  = self._cfg.thumbnail_resolution,
            )
        except RendererError as exc:
            QMessageBox.critical(self, "등록 실패", str(exc))
            self._status_label.setText("")
            return

        self._replace_info(replace(info, thumbnail_path=thumb_path))
        self._status_label.setText(f"썸네일 등록 완료: {info.stem}")

    # ── 배치 처리 ─────────────────────────────────
    def _pick_sd_thumbnail_mode(self) -> str | None:
        dialog = QDialog(self)
        dialog.setWindowTitle("썸네일 생성 방식")
        layout = QVBoxLayout(dialog)

        label = QLabel("SBS/SBSAR 썸네일 생성 방식을 선택하세요.")
        layout.addWidget(label)

        radio_3d = QRadioButton()
        radio_2d = QRadioButton()
        radio_3d.setChecked(True)

        def _refresh_radio_labels() -> None:
            radio_3d.setText(("✓ " if radio_3d.isChecked() else "  ") + "3D")
            radio_2d.setText(("✓ " if radio_2d.isChecked() else "  ") + "2D")

        radio_3d.toggled.connect(_refresh_radio_labels)
        radio_2d.toggled.connect(_refresh_radio_labels)
        _refresh_radio_labels()

        layout.addWidget(radio_3d)
        layout.addWidget(radio_2d)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return "2d" if radio_2d.isChecked() else "3d"

    def _pick_capture_wait(self) -> float | None:
        dialog = QDialog(self)
        dialog.setWindowTitle("스크린샷 대기 시간")
        dialog.setMinimumWidth(300)

        layout = QVBoxLayout(dialog)
        layout.setSpacing(10)
        layout.addWidget(QLabel("파일을 연 뒤 스크린샷을 찍기 전까지 기다릴 시간을 선택하세요."))

        options = [
            ("3초", 3.0),
            ("8초", 8.0),
            ("15초", 15.0),
            ("30초", 30.0),
            ("1분", 60.0),
            ("3분", 180.0),
            ("5분", 300.0),
        ]
        radios: list[tuple[QRadioButton, float]] = []
        for label, seconds in options:
            radio = QRadioButton(label)
            radio.setProperty("base_label", label)
            radio.setProperty("seconds", seconds)
            if seconds == 3.0:
                radio.setChecked(True)
            layout.addWidget(radio)
            radios.append((radio, seconds))

        def _refresh_radio_labels() -> None:
            for radio, _seconds in radios:
                base_label = str(radio.property("base_label"))
                radio.setText(("✓ " if radio.isChecked() else "  ") + base_label)

        for radio, _seconds in radios:
            radio.toggled.connect(_refresh_radio_labels)
        _refresh_radio_labels()

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None

        for radio, seconds in radios:
            if radio.isChecked():
                return seconds
        return 15.0

    def _start_batch(self, folder: Path | None = None) -> None:
        if self._mode == ALL_MODE:
            self._start_all_batch()
        else:
            self._start_mode_batch(self._mode, folder)

    def _start_mode_batch(self, mode: str, folder: Path | None) -> None:
        """한 가지 파일 형식의 썸네일을 생성합니다."""
        if mode == "SP" and not self._check_capture_progs_before_batch():
            return
        options = self._prepare_runner_options(mode)
        if options is None:
            return

        # 체크된 카드가 있으면 선택 파일만 처리 (재스캔 없음, 해시 무관 강제 실행)
        infos        = self._grid.get_checked_infos()
        changed_only = False
        if not infos:
            root = self._resolve_batch_root(folder)
            if root is None:
                return
            self._set_mode(mode)
            self._scan_and_display(root)
            infos        = self._infos
            changed_only = self._cfg.changed_only

        targets = select_targets(infos, changed_only)
        if not targets:
            QMessageBox.information(self, "알림", MODES[mode].empty_message)
            return

        if mode == "SP" and not self._confirm_without_painter():
            return
        if MODES[mode].needs_wait:
            options["capture_wait"] = self._pick_capture_wait()
            if options["capture_wait"] is None:
                return

        runner  = self._create_runner(mode, infos, changed_only, **options)
        summary = self._run_batch(runner, len(targets))
        if summary is not None:
            self._on_batch_done(mode, summary)

    def _resolve_batch_root(self, folder: Path | None) -> Path | None:
        root = folder or self._current_root or self._workspace
        if root:
            return root
        picked = pick_directory(self, "작업 폴더 선택")
        if not picked:
            return None
        self._load_workspace(Path(picked))
        return Path(picked)

    def _prepare_runner_options(self, mode: str) -> dict | None:
        """모드별 외부 프로그램과 옵션을 확인합니다. 진행할 수 없으면 None."""
        if mode == "SD":
            if not self._sd_paths:
                QMessageBox.warning(
                    self, "오류",
                    "SD 경로가 설정되지 않았습니다.\n환경 설정에서 경로를 지정해주세요.",
                )
                return None
            thumbnail_mode = self._pick_sd_thumbnail_mode()
            if thumbnail_mode is None:
                return None
            if thumbnail_mode == "3d" and not self._find_blender():
                self._show_blender_install_message()
                return None
            return {"thumbnail_mode": thumbnail_mode}

        if mode == "FBX":
            blender_exe = self._find_blender()
            if not blender_exe:
                self._show_blender_install_message()
                return None
            return {"blender_exe": blender_exe}

        if mode == "HIP":
            houdini_exe = self._find_houdini()
            if not houdini_exe and not self._confirm(
                "Houdini 없음",
                "Houdini 실행 파일을 찾을 수 없습니다.\n"
                "설정 > 경로 설정에서 Houdini 경로를 지정하세요.\n\n"
                "계속 진행하시겠습니까?",
            ):
                return None
            return {"houdini_exe": houdini_exe}

        return {}

    def _create_runner(
        self, mode: str, infos: list, changed_only: bool, *,
        thumbnail_mode: str = "3d",
        blender_exe: Path | None = None,
        houdini_exe: Path | None = None,
        capture_wait: float | None = None,
    ):
        common = {"changed_only": changed_only, "parent": self}
        if mode == "SD":
            return BatchRunner(infos, self._sd_paths, self._cfg,
                               thumbnail_mode=thumbnail_mode, **common)
        if mode == "SP":
            return SPBatchRunner(infos, self._sp_paths, self._cfg,
                                 save_project=False, capture_wait=capture_wait, **common)
        if mode == "BLENDER":
            return BlendBatchRunner(infos, None, self._cfg, **common)
        if mode == "PSD":
            return PSDThumbnailWorker(infos, self._cfg, **common)
        if mode == "JPG":
            return JPGThumbnailWorker(infos, self._cfg, **common)
        if mode == "FBX":
            return FBXThumbnailWorker(infos, blender_exe, self._cfg,
                                      capture_wait=capture_wait, **common)
        if mode == "HIP":
            return HIPThumbnailWorker(infos, houdini_exe, self._cfg,
                                      capture_wait=capture_wait, **common)
        raise ValueError(f"지원하지 않는 모드: {mode}")

    def _run_batch(self, runner, target_count: int):
        """러너를 실행하고 진행 다이얼로그가 닫힐 때까지 기다린 뒤 요약을 반환합니다."""
        summaries: list = []
        progress = ProgressDialog(target_count, self)
        self._runner, self._progress = runner, progress

        runner.progress_updated.connect(progress.on_progress)
        runner.file_completed.connect(progress.on_file_completed)
        runner.file_completed.connect(self._on_file_done)
        runner.batch_finished.connect(summaries.append)
        runner.batch_finished.connect(progress.on_batch_finished)
        runner.finished.connect(progress.on_runner_stopped)
        progress.cancel_requested.connect(runner.cancel)

        runner.start()
        progress.exec()
        runner.wait()
        runner.deleteLater()
        progress.deleteLater()
        return summaries[0] if summaries else None

    def _confirm(self, title: str, message: str) -> bool:
        """예/아니오 경고창. 기본값은 아니오입니다."""
        answer = QMessageBox.warning(
            self, title, message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _confirm_without_painter(self) -> bool:
        if self._sp_paths and self._sp_paths.has_app():
            return True
        return self._confirm(
            "Substance Painter 없음",
            "Substance Painter 실행 파일을 찾을 수 없습니다.\n"
            "SP 없이는 뷰포트 캡처가 불가능하여 썸네일 생성이 실패합니다.\n\n"
            "설정 > Substance Painter 탭에서 설치 경로를 지정하세요.\n\n"
            "계속 진행하시겠습니까?",
        )

    def _show_blender_install_message(self) -> None:
        QMessageBox.warning(
            self,
            "Blender 설치 필요",
            "이 썸네일 생성 방식은 Blender가 필요합니다.\n\n"
            "현재 컴퓨터에서 Blender 실행 파일을 찾을 수 없습니다.\n"
            "Blender를 설치한 뒤 다시 '썸네일 생성'을 실행해주세요.\n\n"
            "이미 설치되어 있다면 설정 > 경로 설정에서 Blender 경로를 지정해주세요.",
        )

    def _start_all_batch(self) -> None:
        """ALL 모드: self._infos의 파일 타입별로 각 배치 러너를 순차 실행합니다."""
        by_mode = {
            key: [i for i in self._infos if i.file_type == mode.file_type]
            for key, mode in MODES.items()
        }
        by_mode = {key: infos for key, infos in by_mode.items() if infos}

        capture_wait = None
        if any(MODES[key].needs_wait for key in by_mode):
            if not self._check_capture_progs_before_batch():
                return
            capture_wait = self._pick_capture_wait()
            if capture_wait is None:
                return

        changed_only = self._cfg.changed_only
        blender_exe  = self._find_blender()
        houdini_exe  = self._find_houdini()
        blender_needed = any(
            select_targets(by_mode.get(key, []), changed_only) for key in ("SD", "FBX")
        )
        if blender_needed and not blender_exe:
            self._show_blender_install_message()
            return

        # 필요한 프로그램이 없는 형식은 건너뜀
        available = {
            "SP":  bool(self._sp_paths and self._sp_paths.has_app()),
            "SD":  bool(self._sd_paths),
            "FBX": bool(blender_exe),
            "HIP": bool(houdini_exe),
        }
        summaries: dict[str, object] = {}
        for key, infos in by_mode.items():
            targets = select_targets(infos, changed_only)
            if not targets or not available.get(key, True):
                continue
            runner = self._create_runner(
                key, infos, changed_only, blender_exe=blender_exe,
                houdini_exe=houdini_exe, capture_wait=capture_wait,
            )
            summary = self._run_batch(runner, len(targets))
            if summary is not None:
                summaries[MODES[key].file_type] = summary
            if self._progress.cancelled:
                break   # 취소하면 남은 형식도 처리하지 않음

        self._refresh()

        if summaries:
            lines = [
                f"  {t}: 성공 {s.success}개 / 건너뜀 {s.skipped}개 / 실패 {s.failed}개"
                for t, s in summaries.items()
            ]
            QMessageBox.information(self, "전체 처리 완료",
                                    "썸네일 생성 결과:\n" + "\n".join(lines))
        else:
            QMessageBox.information(self, "알림",
                                    "처리할 파일이 없거나 모두 최신 상태입니다.\n"
                                    "재생성이 필요하면 '해시 초기화'를 실행하세요.")

    # ── 배치 완료 콜백 ────────────────────────────
    def _on_file_done(self, result) -> None:
        """파일 하나가 끝날 때마다 카드를 갱신합니다 (모든 러너 공용)."""
        if not result.is_success or not result.thumbnail_path:
            return
        changes = {"thumbnail_path": result.thumbnail_path, "hash_changed": False}
        if getattr(result, "sbsar_path", None):
            changes["sbsar_path"] = result.sbsar_path
        self._grid.refresh_card(replace(result.info, **changes))

    def _on_batch_done(self, mode: str, summary) -> None:
        workspace = self._workspace or self._current_root or Path(".")
        failed_txt = None
        if mode == "SD":
            failed_txt = save_failed_txt(summary, workspace)
            save_report_json(summary, workspace)
        elif mode == "SP":
            self._save_sp_report(summary, workspace)

        self._scan_and_display(self._current_root or workspace)

        if mode == "SD":
            SummaryDialog(summary, failed_txt, workspace, self).exec()
        elif mode == "SP":
            self._show_sp_summary(summary)
        else:
            QMessageBox.information(
                self, f"{MODES[mode].file_type} 썸네일 생성 완료",
                f"성공: {summary.success}개  |  건너뜀: {summary.skipped}개  |  실패: {summary.failed}개\n"
                f"소요 시간: {summary.elapsed_seconds:.1f}초",
            )

    def _show_sp_summary(self, summary: SPBatchSummary) -> None:
        # SP 헤드리스 미지원 여부 감지
        headless_unsupported = summary.failed > 0 and all(
            "헤드리스 미지원" in (r.error_msg or "")
            for r in summary.results
            if not r.is_success and r.status.name == "FAILED_RENDER"
        )
        if headless_unsupported:
            QMessageBox.warning(
                self, "SP 썸네일 생성 실패",
                f"실패: {summary.failed}개  (ZIP 내 썸네일 없음)\n\n"
                "SPP 파일에 내장 썸네일이 없어 자동 생성에 실패했습니다.\n\n"
                "해결 방법:\n"
                "• SP에서 각 프로젝트를 열고 저장(Ctrl+S)하면\n"
                "  다음 실행 시 ZIP 내 썸네일이 자동으로 추출됩니다.",
            )
        else:
            QMessageBox.information(
                self, "SP 썸네일 생성 완료",
                f"성공: {summary.success}개  |  건너뜀: {summary.skipped}개  |  "
                f"실패: {summary.failed}개  |  불량: {summary.blank_removed}개\n"
                f"소요 시간: {summary.elapsed_seconds:.1f}초",
            )

    @staticmethod
    def _save_sp_report(summary: SPBatchSummary, workspace: Path) -> None:
        """SP 배치 결과를 JSON 파일로 저장합니다."""
        import json
        from datetime import datetime
        ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = workspace / f"sp_report_{ts}.json"
        data = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "workspace":    str(workspace),
            "summary": {
                "total":           summary.total,
                "success":         summary.success,
                "failed":          summary.failed,
                "blank_removed":   summary.blank_removed,
                "skipped":         summary.skipped,
                "elapsed_seconds": round(summary.elapsed_seconds, 1),
            },
            "files": [
                {
                    "path":       str(r.info.spp_path),
                    "status":     r.tag,
                    "thumbnail":  str(r.thumbnail_path) if r.thumbnail_path else None,
                    "elapsed_ms": r.elapsed_ms,
                    "error":      r.error_msg or None,
                }
                for r in summary.results
            ],
        }
        try:
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    # ── 해시 초기화 ───────────────────────────────
    def _reset_hashes_toolbar(self) -> None:
        # 체크된 항목이 없으면 마지막 클릭 카드를 단일 대상으로 사용
        checked = self._grid.get_checked_infos()
        targets = checked or ([self._last_clicked_info] if self._last_clicked_info else [])
        if targets:
            self._reset_hashes_of(targets)
            if checked:
                self._grid.clear_checks()
            return

        root = self._current_root or self._workspace
        if not root:
            QMessageBox.warning(
                self, "작업 폴더 없음",
                "먼저 작업 폴더를 선택하거나 파일을 검색하세요.",
            )
            return
        if self._confirm(
            "해시 초기화 확인",
            "SHA-256 해시 파일과 _preview.png 썸네일을 모두 삭제합니다.\n"
            f"대상: '{root.name}' 하위의 모든 파일 형식\n\n"
            "⚠ 직접 등록한 썸네일도 함께 삭제되며,\n"
            f"다음 썸네일 생성 시 {self._regenerate_hint()}\n\n"
            "계속하시겠습니까?",
        ):
            self._reset_hashes_in(root)

    def _regenerate_hint(self) -> str:
        if self._mode == ALL_MODE:
            return "전체 파일을 다시 처리합니다."
        return MODES[self._mode].regenerate_hint

    def _reset_hashes_of(self, targets: list) -> None:
        """선택한 파일의 해시를 삭제합니다. SBS 이외의 형식은 썸네일도 함께 삭제합니다."""
        with_preview = any(i.file_type != "SBS" for i in targets)
        label = "해시/썸네일" if with_preview else "해시"
        name  = f"'{targets[0].sbs_path.name}'" if len(targets) == 1 else f"선택한 {len(targets)}개 파일"
        extra = "SBS 이외의 파일은 썸네일(_preview.png)도 함께 삭제합니다.\n" if with_preview else ""
        if not self._confirm(
            "해시 초기화 확인",
            f"{name}의 SHA-256 해시를 삭제합니다.\n{extra}\n"
            "⚠ 해당 파일이 '변경됨'으로 처리되어\n"
            "다음 썸네일 생성 시 다시 렌더링됩니다.\n\n"
            "계속하시겠습니까?",
        ):
            return

        count = 0
        for info in targets:
            paths = [info.hash_path]
            if info.file_type != "SBS" and info.thumbnail_path:
                paths.append(info.thumbnail_path)
            for path in paths:
                if path.exists():
                    path.unlink(missing_ok=True)
                    count += 1
            # 재스캔 없이 카드 즉시 갱신
            self._replace_info(replace(info, hash_changed=True, thumbnail_path=None))
        self._status_label.setText(f"{label} 초기화 완료: {count}개 삭제")

    def _reset_hashes_in(self, folder: Path) -> None:
        hash_count = delete_hashes_in_folder(folder)
        prev_count = delete_sp_previews_in_folder(folder)
        QMessageBox.information(
            self, "완료",
            f"해시 {hash_count}개, 썸네일(_preview.png) {prev_count}개를 삭제했습니다.\n"
            f"다시 '썸네일 생성'을 실행하면 {self._regenerate_hint()}",
        )
        self._current_root = folder
        self._refresh()

    def _delete_textures_toolbar(self) -> None:
        """선택한 파일의 Textures 폴더를 삭제합니다. 선택 없으면 현재 폴더 전체 대상."""
        checked = self._grid.get_checked_infos()
        if checked:
            candidates = [
                getattr(i, "textures_dir", None) or i.sbs_path.parent / "Textures"
                for i in checked
            ]
            # 같은 폴더의 파일들은 Textures 폴더를 공유하므로 중복 제거
            folders = [p for p in dict.fromkeys(candidates) if p.is_dir()]
            empty   = "선택한 파일 옆에 Textures 폴더가 없습니다."
            listing = "\n".join(f"• {f.parent.name}/{f.name}/" for f in folders[:10])
            if len(folders) > 10:
                listing += f"\n  … 외 {len(folders) - 10}개"
            question = f"아래 {len(folders)}개 Textures 폴더를 삭제합니다:\n\n{listing}"
        else:
            root = self._current_root or self._workspace
            if not root:
                QMessageBox.warning(
                    self, "작업 폴더 없음",
                    "먼저 작업 폴더를 선택하거나 파일을 검색하세요.",
                )
                return
            folders  = [p for p in root.rglob("Textures") if p.is_dir()]
            empty    = f"'{root.name}' 하위에 Textures 폴더가 없습니다."
            question = f"'{root.name}' 하위의 Textures 폴더 {len(folders)}개를 모두 삭제합니다."

        if not folders:
            QMessageBox.information(self, "알림", empty)
            return
        if not self._confirm(
            "텍스처 삭제 확인",
            f"{question}\n\n⚠ 이 작업은 되돌릴 수 없습니다.\n계속하시겠습니까?",
        ):
            return

        count = 0
        for folder in folders:
            try:
                shutil.rmtree(folder)
                count += 1
            except OSError:
                pass
        if checked:
            self._grid.clear_checks()
        self._status_label.setText(f"텍스처 삭제 완료: {count}개 폴더 삭제")

    # ── 새로 고침 ─────────────────────────────────
    def _refresh(self) -> None:
        root = self._current_root or self._workspace
        if root:
            self._scan_and_display(root)

    # ── 썸네일 크기 슬라이더 ──────────────────────
    def _on_card_size_changed(self, value: int) -> None:
        self._size_value_label.setText(f"{value}px")
        self._size_slider.setToolTip(f"썸네일 크기: {value}px")
        self._grid.set_card_size(value)
        self._cfg.card_size = value
        save_config(self._cfg)

    # ── 설정 ──────────────────────────────────────
    def _open_settings(self) -> None:
        dlg = SettingsDialog(self._cfg, self)
        if dlg.exec():
            self._cfg = load_config()
            apply_theme(self._cfg.theme)
            self._grid.set_card_size(self._cfg.card_size)
            self._size_slider.setValue(self._cfg.card_size)
            self._init_sd_paths()
            self._init_sp_paths()
            self._refresh()

    # ── 별점 필터 ─────────────────────────────────
    def _on_rating_changed(self, info, stars: int) -> None:
        """카드 별점 변경 시 self._infos 내 해당 항목을 갱신하고 필터 재적용.
        별점을 0으로 해제하면 min_rating 필터도 초기화해 전체를 표시한다."""
        for i, item in enumerate(self._infos):
            if item.sbs_path == info.sbs_path:
                self._infos[i] = replace(item, rating=stars)
                break
        if stars == 0 and self._min_rating > 0:
            self._min_rating = 0
        self._apply_filter(self._search.text())

    def _filter_by_min_rating(self, stars: int) -> None:
        self._min_rating = stars
        self._apply_filter(self._search.text())

    def _update_rating_filter_label(self) -> None:
        if self._min_rating > 0:
            self._mode_label.setToolTip(f"★{self._min_rating} 이상 필터 중 (0 키로 해제)")
        else:
            self._mode_label.setToolTip("")

    def _reset_filters(self) -> None:
        """검색어·별점 필터·태그 선택을 모두 초기화하고 전체 썸네일을 표시한다."""
        self._min_rating = 0
        self._active_tag = None
        self._search.blockSignals(True)
        self._search.clear()
        self._search.blockSignals(False)
        self._grid.reset_tag_selection()
        self._apply_filter("")

    # ── 즐겨찾기 ──────────────────────────────────
    def _on_favorite_toggled(self, info) -> None:
        """카드 우클릭 즐겨찾기 토글 후 폴더 트리 패널 갱신.
        체크된 카드가 있으면 전부 같은 방향(등록/해제)으로 일괄 처리한다."""
        from core.favorites import add_favorite, is_favorite, remove_favorite

        # 카드가 이미 토글된 후이므로 현재 상태로 방향 판단
        now_is_fav = is_favorite(info.sbs_path)

        # 체크된 카드들에 같은 동작 적용 (우클릭 카드 자신 제외)
        checked = self._grid.get_checked_infos()
        for item in checked:
            if item.sbs_path == info.sbs_path:
                continue
            if now_is_fav:
                add_favorite(item.sbs_path)
            else:
                remove_favorite(item.sbs_path)
            self._grid.refresh_card(item)

        if checked:
            self._grid.clear_checks()

        self._folder_tree.refresh_favorites()
        self._update_fav_toolbar_icon(info.sbs_path)
        if not now_is_fav:
            self._reset_filters()

    def _toggle_favorite_toolbar(self) -> None:
        """툴바 즐겨찾기 버튼.
        체크된 카드가 있으면 전부 즐겨찾기 등록, 없으면 마지막 클릭 카드를 토글."""
        from core.favorites import add_favorite, toggle_favorite

        checked = self._grid.get_checked_infos()
        if checked:
            # 체크된 카드 전부 즐겨찾기 등록 (이미 등록된 것은 무시)
            for info in checked:
                add_favorite(info.sbs_path)
                self._grid.refresh_card(info)
            self._grid.clear_checks()
            self._folder_tree.refresh_favorites()
            self._update_fav_toolbar_icon(
                checked[-1].sbs_path if checked else None
            )
            return

        # 단일 카드 토글 (체크 없을 때)
        if self._last_clicked_info is None:
            return
        added = toggle_favorite(self._last_clicked_info.sbs_path)
        self._folder_tree.refresh_favorites()
        self._update_fav_toolbar_icon(self._last_clicked_info.sbs_path)
        self._grid.refresh_card(self._last_clicked_info)
        if not added:
            self._reset_filters()

    def _update_fav_toolbar_icon(self, path) -> None:
        from core.favorites import is_favorite
        if path is None:
            return
        if self._last_clicked_info and self._last_clicked_info.sbs_path == path:
            self._act_fav.setText("★ 즐겨찾기" if is_favorite(path) else "☆ 즐겨찾기")

    def _on_favorite_file_requested(self, path: Path) -> None:
        """즐겨찾기 패널 클릭 → 해당 파일이 속한 폴더로 이동 후 그 파일만 표시."""
        if not path.exists():
            QMessageBox.warning(self, "파일 없음", f"파일을 찾을 수 없습니다:\n{path}")
            self._folder_tree.refresh_favorites()
            return
        folder = path.parent
        self._current_root = folder
        # 파일 형식에 맞는 모드로 폴더를 스캔 (전체 모드는 그대로 유지)
        mode = mode_for_path(path)
        if mode and self._mode != ALL_MODE:
            self._set_mode(mode.key)
        self._scan_and_display(folder)
        # 파일명으로 검색 필터 적용
        self._search.setText(path.stem)

    # ── 캡처 프로그램 차단 ────────────────────────
    def _check_capture_progs_before_batch(self) -> bool:
        """
        화면 캡처 프로그램이 실행 중이면 종료 여부를 묻습니다.
        배치를 계속 진행하면 True, 취소하면 False 반환.
        """
        from core.capture_blocker import find_running_capture_procs, terminate_procs
        import time

        procs = find_running_capture_procs()
        if not procs:
            return True

        names = "\n  • ".join(d for _, _, d in procs)
        msg = QMessageBox(self)
        msg.setWindowTitle("화면 캡처 프로그램 감지")
        msg.setText(
            f"다음 화면 캡처 프로그램이 실행 중입니다:\n\n  • {names}\n\n"
            "썸네일 생성(스크린샷) 중 화면을 가로챌 수 있습니다.\n"
            "지금 종료하시겠습니까?"
        )
        msg.addButton("종료 후 계속", QMessageBox.ButtonRole.YesRole)
        msg.addButton("그냥 계속",    QMessageBox.ButtonRole.AcceptRole)
        msg.addButton("취소",         QMessageBox.ButtonRole.RejectRole)
        msg.exec()

        role = msg.buttonRole(msg.clickedButton())
        if role == QMessageBox.ButtonRole.RejectRole:
            return False
        if role == QMessageBox.ButtonRole.YesRole:
            pids = [p for p, _, _ in procs]
            terminate_procs(pids)
            time.sleep(1.0)
        return True

    # ── 단축키 ────────────────────────────────────
    def keyPressEvent(self, event) -> None:
        # 검색창에 포커스 있을 때 숫자 키는 텍스트 입력으로 처리
        if not self._search.hasFocus():
            key = event.key()
            if Qt.Key.Key_0 <= key <= Qt.Key.Key_5:
                self._filter_by_min_rating(key - Qt.Key.Key_0)
                return
            if key == Qt.Key.Key_6:
                self._filter_by_min_rating(0)
                return

        if event.matches(QKeySequence.StandardKey.Copy):
            text = self._status_label.text()
            if Path(text).exists():
                copy_to_clipboard(text)
        super().keyPressEvent(event)
