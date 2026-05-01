"""
ui/settings_dialog.py — 환경 설정 다이얼로그
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)

from core.blender_finder import find_blender
from core.houdini_finder import find_houdini
from core.config import AppConfig, save_config
from core.sampler_finder import find_sampler_sbsrender
from core.sd_finder import find_sd_paths, make_paths_from_dir
from core.sp_finder import find_sp_paths


class SettingsDialog(QDialog):
    def __init__(self, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self._cfg = cfg
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setWindowTitle("환경 설정")
        self.setMinimumWidth(560)

        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(self._tab_paths(),    "경로 설정")
        tabs.addTab(self._tab_render(),   "렌더링")
        tabs.addTab(self._tab_hash(),     "해시 / 변경 감지")
        tabs.addTab(self._tab_security(), "보안")
        tabs.addTab(self._tab_ui(),       "테마")
        layout.addWidget(tabs)

        # 확인 / 취소
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_cancel = QPushButton("취소")
        btn_cancel.setObjectName("secondary")
        btn_cancel.clicked.connect(self.reject)
        btn_ok = QPushButton("저장")
        btn_ok.clicked.connect(self._save)
        btn_row.addWidget(btn_cancel)
        btn_row.addWidget(btn_ok)
        layout.addLayout(btn_row)

    # ── 탭: 경로 설정 ─────────────────────────────
    def _tab_paths(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        # SD 설치 경로
        g1 = QGroupBox("Substance Designer 설치 경로")
        f1 = QFormLayout(g1)
        self._sd_path = QLineEdit(self._cfg.sd_install_path)
        row_sd = QHBoxLayout()
        row_sd.addWidget(self._sd_path)
        btn_auto = QPushButton("자동 탐색")
        btn_auto.setObjectName("secondary")
        btn_auto.clicked.connect(self._auto_find_sd)
        btn_browse_sd = QPushButton("…")
        btn_browse_sd.setObjectName("secondary")
        btn_browse_sd.setFixedWidth(32)
        btn_browse_sd.clicked.connect(lambda: self._browse_dir(self._sd_path))
        row_sd.addWidget(btn_auto)
        row_sd.addWidget(btn_browse_sd)
        f1.addRow("경로:", row_sd)
        layout.addWidget(g1)

        # Substance Painter 설치 경로
        g_sp = QGroupBox("Substance Painter 설치 경로")
        f_sp = QFormLayout(g_sp)
        self._sp_path = QLineEdit(self._cfg.sp_install_path)
        row_sp = QHBoxLayout()
        row_sp.addWidget(self._sp_path)
        btn_auto_sp = QPushButton("자동 탐색")
        btn_auto_sp.setObjectName("secondary")
        btn_auto_sp.clicked.connect(self._auto_find_sp)
        btn_browse_sp = QPushButton("…")
        btn_browse_sp.setObjectName("secondary")
        btn_browse_sp.setFixedWidth(32)
        btn_browse_sp.clicked.connect(lambda: self._browse_dir(self._sp_path))
        row_sp.addWidget(btn_auto_sp)
        row_sp.addWidget(btn_browse_sp)
        f_sp.addRow("경로:", row_sp)
        lbl_sp_hint = QLabel(
            "썸네일 생성(뷰포트 캡처), SPP 더블클릭 열기, 텍스처 export 시 사용합니다.\n"
            "비워 두면 SP가 실행되지 않아 썸네일 생성이 실패할 수 있습니다."
        )
        lbl_sp_hint.setObjectName("dim")
        lbl_sp_hint.setWordWrap(True)
        f_sp.addRow(lbl_sp_hint)
        self._sp_preset = QLineEdit(self._cfg.sp_export_preset)
        f_sp.addRow("Export 프리셋:", self._sp_preset)
        lbl_preset = QLabel("SP 내보내기 프리셋 이름 (예: PBR Metallic Roughness)")
        lbl_preset.setObjectName("dim")
        f_sp.addRow(lbl_preset)
        layout.addWidget(g_sp)

        # Substance 3D Sampler 설치 경로
        g_sampler = QGroupBox("Substance 3D Sampler 설치 경로")
        f_sampler = QFormLayout(g_sampler)
        self._sampler_path = QLineEdit(self._cfg.sampler_install_path)
        row_sampler = QHBoxLayout()
        row_sampler.addWidget(self._sampler_path)
        btn_auto_sampler = QPushButton("자동 탐색")
        btn_auto_sampler.setObjectName("secondary")
        btn_auto_sampler.clicked.connect(self._auto_find_sampler)
        btn_browse_sampler = QPushButton("…")
        btn_browse_sampler.setObjectName("secondary")
        btn_browse_sampler.setFixedWidth(32)
        btn_browse_sampler.clicked.connect(lambda: self._browse_dir(self._sampler_path))
        row_sampler.addWidget(btn_auto_sampler)
        row_sampler.addWidget(btn_browse_sampler)
        f_sampler.addRow("경로:", row_sampler)
        lbl_sampler_hint = QLabel(
            "SBSAR 파일을 열고 스크린샷을 찍어 썸네일로 저장합니다.\n"
            "경로를 지정하면 sbsrender / Blender 방식 대신 3D Sampler를 우선 사용합니다.\n"
            "비워 두면 sbsrender + Blender 방식으로 폴백합니다."
        )
        lbl_sampler_hint.setObjectName("dim")
        lbl_sampler_hint.setWordWrap(True)
        f_sampler.addRow(lbl_sampler_hint)
        layout.addWidget(g_sampler)

        # Blender 실행 파일 경로
        g_blender = QGroupBox("Blender 설치 경로")
        f_blender = QFormLayout(g_blender)
        self._blender_path = QLineEdit(self._cfg.blender_path)
        row_blender = QHBoxLayout()
        row_blender.addWidget(self._blender_path)
        btn_auto_blender = QPushButton("자동 탐색")
        btn_auto_blender.setObjectName("secondary")
        btn_auto_blender.clicked.connect(self._auto_find_blender)
        btn_browse_blender = QPushButton("…")
        btn_browse_blender.setObjectName("secondary")
        btn_browse_blender.setFixedWidth(32)
        btn_browse_blender.clicked.connect(
            lambda: self._browse_file(self._blender_path, "Blender 실행 파일 (blender.exe *.exe)")
        )
        row_blender.addWidget(btn_auto_blender)
        row_blender.addWidget(btn_browse_blender)
        f_blender.addRow("경로:", row_blender)
        lbl_blender_hint = QLabel("비워 두면 자동 탐색합니다.  Blender 4.x 권장.")
        lbl_blender_hint.setObjectName("dim")
        f_blender.addRow(lbl_blender_hint)
        layout.addWidget(g_blender)

        # Houdini 실행 파일 경로
        g_houdini = QGroupBox("Houdini 설치 경로")
        f_houdini = QFormLayout(g_houdini)
        self._houdini_path = QLineEdit(getattr(self._cfg, "houdini_path", ""))
        row_houdini = QHBoxLayout()
        row_houdini.addWidget(self._houdini_path)
        btn_auto_houdini = QPushButton("자동 탐색")
        btn_auto_houdini.setObjectName("secondary")
        btn_auto_houdini.clicked.connect(self._auto_find_houdini)
        btn_browse_houdini = QPushButton("…")
        btn_browse_houdini.setObjectName("secondary")
        btn_browse_houdini.setFixedWidth(32)
        btn_browse_houdini.clicked.connect(
            lambda: self._browse_file(self._houdini_path, "Houdini 실행 파일 (houdini.exe *.exe)")
        )
        row_houdini.addWidget(btn_auto_houdini)
        row_houdini.addWidget(btn_browse_houdini)
        f_houdini.addRow("경로:", row_houdini)
        lbl_houdini_hint = QLabel(
            "HIP 파일 썸네일 자동 생성에 사용합니다.\n"
            "비워 두면 HFS 환경변수 → 레지스트리 순으로 자동 탐색합니다."
        )
        lbl_houdini_hint.setObjectName("dim")
        lbl_houdini_hint.setWordWrap(True)
        f_houdini.addRow(lbl_houdini_hint)
        layout.addWidget(g_houdini)

        # sphere.obj
        g2 = QGroupBox("sphere.obj 메쉬 경로")
        f2 = QFormLayout(g2)
        self._use_default_sphere = QCheckBox("번들 기본값 사용")
        self._use_default_sphere.setChecked(not self._cfg.sphere_obj_path)
        self._sphere_path = QLineEdit(self._cfg.sphere_obj_path)
        self._sphere_path.setEnabled(bool(self._cfg.sphere_obj_path))
        self._use_default_sphere.toggled.connect(
            lambda checked: self._sphere_path.setEnabled(not checked)
        )
        row_sphere = QHBoxLayout()
        row_sphere.addWidget(self._sphere_path)
        btn_browse_sphere = QPushButton("…")
        btn_browse_sphere.setObjectName("secondary")
        btn_browse_sphere.setFixedWidth(32)
        btn_browse_sphere.clicked.connect(
            lambda: self._browse_file(self._sphere_path, "OBJ 파일 (*.obj)")
        )
        row_sphere.addWidget(btn_browse_sphere)
        f2.addRow(self._use_default_sphere)
        f2.addRow("경로:", row_sphere)
        layout.addWidget(g2)

        # HDR
        g3 = QGroupBox("환경 HDR 경로")
        f3 = QFormLayout(g3)
        self._use_default_hdr = QCheckBox("번들 기본값 사용")
        self._use_default_hdr.setChecked(not self._cfg.hdr_path)
        self._hdr_path = QLineEdit(self._cfg.hdr_path)
        self._hdr_path.setEnabled(bool(self._cfg.hdr_path))
        self._use_default_hdr.toggled.connect(
            lambda checked: self._hdr_path.setEnabled(not checked)
        )
        row_hdr = QHBoxLayout()
        row_hdr.addWidget(self._hdr_path)
        btn_browse_hdr = QPushButton("…")
        btn_browse_hdr.setObjectName("secondary")
        btn_browse_hdr.setFixedWidth(32)
        btn_browse_hdr.clicked.connect(
            lambda: self._browse_file(self._hdr_path, "HDR 파일 (*.hdr *.exr)")
        )
        row_hdr.addWidget(btn_browse_hdr)
        f3.addRow(self._use_default_hdr)
        f3.addRow("경로:", row_hdr)
        layout.addWidget(g3)

        # SBSAR 출력 위치
        g4 = QGroupBox("SBSAR 출력 위치")
        f4 = QFormLayout(g4)
        self._sbsar_mode = QComboBox()
        self._sbsar_mode.addItem("SBS 파일과 동일 폴더", "same_as_sbs")
        self._sbsar_mode.addItem("사용자 지정 폴더",      "custom")
        idx = 1 if self._cfg.sbsar_output_mode == "custom" else 0
        self._sbsar_mode.setCurrentIndex(idx)
        self._sbsar_custom = QLineEdit(self._cfg.sbsar_custom_output)
        self._sbsar_custom.setEnabled(idx == 1)
        self._sbsar_mode.currentIndexChanged.connect(
            lambda i: self._sbsar_custom.setEnabled(i == 1)
        )
        row_sbsar = QHBoxLayout()
        row_sbsar.addWidget(self._sbsar_custom)
        btn_browse_sbsar = QPushButton("…")
        btn_browse_sbsar.setObjectName("secondary")
        btn_browse_sbsar.setFixedWidth(32)
        btn_browse_sbsar.clicked.connect(lambda: self._browse_dir(self._sbsar_custom))
        row_sbsar.addWidget(btn_browse_sbsar)
        f4.addRow("모드:", self._sbsar_mode)
        f4.addRow("폴더:", row_sbsar)
        layout.addWidget(g4)

        layout.addStretch()
        return w

    # ── 탭: 렌더링 ───────────────────────────────
    def _tab_render(self) -> QWidget:
        w = QWidget()
        layout = QFormLayout(w)

        self._resolution = QComboBox()
        for r in (256, 512, 1024):
            self._resolution.addItem(f"{r}px", r)
        self._resolution.setCurrentIndex(
            [256, 512, 1024].index(self._cfg.thumbnail_resolution)
            if self._cfg.thumbnail_resolution in (256, 512, 1024) else 1
        )
        layout.addRow("썸네일 해상도:", self._resolution)

        # 테셀레이션 슬라이더
        tess_row = QHBoxLayout()
        self._tessellation = QSlider(Qt.Orientation.Horizontal)
        self._tessellation.setRange(1, 8)
        self._tessellation.setValue(self._cfg.tessellation)
        self._tess_label = QLabel(str(self._cfg.tessellation))
        self._tessellation.valueChanged.connect(
            lambda v: self._tess_label.setText(str(v))
        )
        tess_row.addWidget(self._tessellation)
        tess_row.addWidget(self._tess_label)
        layout.addRow("테셀레이션:", tess_row)

        # 노출 슬라이더
        exp_row = QHBoxLayout()
        self._exposure = QDoubleSpinBox()
        self._exposure.setRange(-3.0, 3.0)
        self._exposure.setSingleStep(0.1)
        self._exposure.setValue(self._cfg.exposure)
        exp_row.addWidget(self._exposure)
        layout.addRow("노출 (Exposure):", exp_row)

        # 워커 수
        self._workers = QSpinBox()
        self._workers.setRange(1, 16)
        self._workers.setValue(self._cfg.worker_count or 1)
        self._workers.setSpecialValueText("자동 (CPU×50%)")
        layout.addRow("병렬 워커 수:", self._workers)

        # 불량 이미지 제거
        self._validate = QCheckBox("불량 이미지 자동 제거 (완전 흑/백/단색)")
        self._validate.setChecked(self._cfg.validate_images)
        layout.addRow(self._validate)

        # 3D Sampler 렌더링 대기 시간
        self._sampler_load_wait = QSpinBox()
        self._sampler_load_wait.setRange(5, 120)
        self._sampler_load_wait.setSuffix(" 초")
        self._sampler_load_wait.setValue(getattr(self._cfg, "sampler_load_wait", 80))
        self._sampler_load_wait.setToolTip(
            "3D Sampler로 SBSAR를 열었을 때 재질이 렌더링될 때까지 대기하는 시간입니다.\n"
            "복잡한 재질은 더 긴 대기 시간이 필요할 수 있습니다."
        )
        layout.addRow("3D Sampler 렌더링 대기:", self._sampler_load_wait)

        # Blender Frame All + 렌더 대기 시간
        self._blend_load_wait = QSpinBox()
        self._blend_load_wait.setRange(5, 120)
        self._blend_load_wait.setSuffix(" 초")
        self._blend_load_wait.setValue(getattr(self._cfg, "blend_load_wait", 20))
        self._blend_load_wait.setToolTip(
            "Blender로 .blend 파일을 열었을 때 Frame All + OpenGL 렌더가 완료될 때까지\n"
            "대기하는 시간입니다. 씬이 복잡하거나 에셋이 많으면 늘려주세요."
        )
        layout.addRow("Blender 렌더링 대기:", self._blend_load_wait)

        # Houdini 씬 로드 대기 시간
        self._hip_load_wait = QSpinBox()
        self._hip_load_wait.setRange(5, 300)
        self._hip_load_wait.setSuffix(" 초")
        self._hip_load_wait.setValue(getattr(self._cfg, "hip_load_wait", 60))
        self._hip_load_wait.setToolTip(
            "Houdini로 .hip 파일을 열었을 때 씬 로드 + Frame All이 완료될 때까지\n"
            "대기하는 시간입니다. 대형 씬은 더 긴 시간이 필요할 수 있습니다."
        )
        layout.addRow("Houdini 씬 로드 대기:", self._hip_load_wait)

        return w

    # ── 탭: 해시 ─────────────────────────────────
    def _tab_hash(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        self._changed_only = QCheckBox("변경된 파일만 처리 (해시 비교)")
        self._changed_only.setChecked(self._cfg.changed_only)
        layout.addWidget(self._changed_only)

        btn_reset = QPushButton("전체 해시 초기화 (모든 .sha256 삭제)")
        btn_reset.setObjectName("secondary")
        btn_reset.clicked.connect(self._reset_all_hashes)
        layout.addWidget(btn_reset)
        layout.addStretch()
        return w

    # ── 탭: 보안 ─────────────────────────────────
    def _tab_security(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)

        from pathlib import Path as _Path
        env_path = _Path(__file__).parent.parent / ".env"
        lbl = QLabel(f".env 파일 경로:\n{env_path}")
        lbl.setObjectName("dim")
        lbl.setWordWrap(True)
        layout.addWidget(lbl)

        btn = QPushButton(".env 파일 편집 (메모장)")
        btn.setObjectName("secondary")
        btn.clicked.connect(lambda: self._open_env(env_path))
        layout.addWidget(btn)

        notice = QLabel(
            "API 키는 반드시 .env 파일에만 저장하세요.\n"
            "설정 파일(config.json)에는 절대 API 키를 저장하지 않습니다."
        )
        notice.setObjectName("dim")
        notice.setWordWrap(True)
        layout.addWidget(notice)
        layout.addStretch()
        return w

    # ── 탭: 테마 ─────────────────────────────────
    def _tab_ui(self) -> QWidget:
        w = QWidget()
        layout = QFormLayout(w)
        self._theme = QComboBox()
        self._theme.addItem("다크", "dark")
        self._theme.addItem("라이트", "light")
        self._theme.setCurrentIndex(0 if self._cfg.theme == "dark" else 1)
        layout.addRow("테마:", self._theme)

        self._card_size = QComboBox()
        for s in (128, 196, 256):
            self._card_size.addItem(f"{s}px", s)
        sizes = [128, 196, 256]
        self._card_size.setCurrentIndex(
            sizes.index(self._cfg.card_size) if self._cfg.card_size in sizes else 1
        )
        layout.addRow("카드 크기:", self._card_size)
        return w

    # ── 저장 ──────────────────────────────────────
    def _save(self) -> None:
        self._cfg.sd_install_path      = self._sd_path.text().strip()
        self._cfg.sampler_install_path = self._sampler_path.text().strip()
        self._cfg.sp_install_path      = self._sp_path.text().strip()
        self._cfg.sp_export_preset     = self._sp_preset.text().strip() or "PBR Metallic Roughness"
        self._cfg.blender_path         = self._blender_path.text().strip()
        self._cfg.houdini_path         = self._houdini_path.text().strip()
        self._cfg.sphere_obj_path = "" if self._use_default_sphere.isChecked() else self._sphere_path.text().strip()
        self._cfg.hdr_path        = "" if self._use_default_hdr.isChecked() else self._hdr_path.text().strip()
        self._cfg.sbsar_output_mode   = self._sbsar_mode.currentData()
        self._cfg.sbsar_custom_output = self._sbsar_custom.text().strip()
        self._cfg.thumbnail_resolution = self._resolution.currentData()
        self._cfg.tessellation = self._tessellation.value()
        self._cfg.exposure     = self._exposure.value()
        self._cfg.worker_count = self._workers.value()
        self._cfg.validate_images  = self._validate.isChecked()
        self._cfg.sampler_load_wait = self._sampler_load_wait.value()
        self._cfg.blend_load_wait   = self._blend_load_wait.value()
        self._cfg.hip_load_wait     = self._hip_load_wait.value()
        self._cfg.changed_only = self._changed_only.isChecked()
        self._cfg.theme        = self._theme.currentData()
        self._cfg.card_size    = self._card_size.currentData()
        save_config(self._cfg)
        self.accept()

    # ── 헬퍼 ──────────────────────────────────────
    def _auto_find_sd(self) -> None:
        paths = find_sd_paths()
        if paths:
            self._sd_path.setText(str(paths.sbsrender.parent))
        else:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "탐색 실패", "Substance Designer를 자동으로 찾을 수 없습니다.\n직접 경로를 입력해주세요.")

    def _auto_find_sp(self) -> None:
        paths = find_sp_paths()
        if paths and paths.has_app():
            self._sp_path.setText(str(paths.sp_app.parent))
        else:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(
                self, "탐색 실패",
                "Substance Painter를 자동으로 찾을 수 없습니다.\n직접 경로를 입력해주세요.",
            )

    def _auto_find_sampler(self) -> None:
        exe = find_sampler_sbsrender()
        if exe:
            self._sampler_path.setText(str(exe.parent))
        else:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(
                self, "탐색 실패",
                "Substance 3D Sampler를 자동으로 찾을 수 없습니다.\n직접 경로를 입력해주세요.",
            )

    def _auto_find_blender(self) -> None:
        exe = find_blender()
        if exe:
            self._blender_path.setText(str(exe))
        else:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "탐색 실패", "Blender를 자동으로 찾을 수 없습니다.\n직접 경로를 입력해주세요.")

    def _auto_find_houdini(self) -> None:
        exe = find_houdini()
        if exe:
            self._houdini_path.setText(str(exe))
        else:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(
                self, "탐색 실패",
                "Houdini를 자동으로 찾을 수 없습니다.\n"
                "직접 경로를 입력하거나 HFS 환경변수를 설정해주세요.",
            )

    def _browse_dir(self, widget: QLineEdit) -> None:
        from utils.file_ops import pick_directory
        d = pick_directory(self, "폴더 선택", widget.text())
        if d:
            widget.setText(d)

    def _browse_file(self, widget: QLineEdit, filter_: str) -> None:
        from utils.file_ops import pick_file
        f = pick_file(self, "파일 선택", filter_, widget.text())
        if f:
            widget.setText(f)

    def _reset_all_hashes(self) -> None:
        from PySide6.QtWidgets import QMessageBox
        ans = QMessageBox.question(
            self, "해시 초기화",
            "모든 .sha256 파일을 삭제합니다. 다음 실행 시 전체 파일이 재렌더링됩니다.\n계속하시겠습니까?",
        )
        if ans == QMessageBox.StandardButton.Yes:
            from pathlib import Path
            cfg_path = Path(self._cfg.last_workspace)
            if cfg_path.exists():
                count = 0
                for h in cfg_path.rglob("*.sha256"):
                    h.unlink(missing_ok=True)
                    count += 1
                QMessageBox.information(self, "완료", f"{count}개의 해시 파일을 삭제했습니다.")

    def _open_env(self, env_path: Path) -> None:
        if not env_path.exists():
            env_path.write_text("# .env\n", encoding="utf-8")
        if sys.platform == "win32":
            subprocess.run(["notepad", str(env_path)], shell=False)
        elif sys.platform == "darwin":
            subprocess.run(["open", "-t", str(env_path)], shell=False)
        else:
            subprocess.run(["xdg-open", str(env_path)], shell=False)
