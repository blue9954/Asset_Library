"""
ui/scan_worker.py — 파일 스캔 백그라운드 워커 (SD / SP / BLENDER / PSD)
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from core.config import AppConfig


class ScanWorker(QThread):
    """
    SBS / SPP / BLEND / PSD 파일 스캔을 백그라운드 스레드에서 실행합니다.

    Signals
    -------
    progress(count, filename)
        파일 발견 시마다 발송
    finished(list)
        스캔 완료 후 SBSFileInfo / SPPFileInfo / BlenderFileInfo 목록 발송
    """
    progress = Signal(int, str)
    finished = Signal(list)

    def __init__(self, root: Path, mode: str, cfg: AppConfig, parent=None):
        super().__init__(parent)
        self._root = root
        self._mode = mode
        self._cfg  = cfg

    def run(self) -> None:
        from core.hasher import update_changed_flags

        def _cb(count: int, name: str) -> None:
            self.progress.emit(count, name)

        try:
            if self._mode == "SP":
                from core.sp_scanner import scan_spp_files
                results = scan_spp_files(self._root, progress_callback=_cb)
            elif self._mode == "BLENDER":
                from core.blender_scanner import scan_blend_files
                results = scan_blend_files(self._root, progress_callback=_cb)
            elif self._mode == "PSD":
                from core.psd_scanner import scan_psd_files
                results = scan_psd_files(self._root, progress_callback=_cb)
            elif self._mode == "JPG":
                from core.jpg_scanner import scan_jpg_files
                results = scan_jpg_files(self._root, progress_callback=_cb)
            elif self._mode == "FBX":
                from core.fbx_scanner import scan_fbx_files
                results = scan_fbx_files(self._root, progress_callback=_cb)
            elif self._mode == "HIP":
                from core.hip_scanner import scan_hip_files
                results = scan_hip_files(self._root, progress_callback=_cb)
            else:
                from core.scanner import scan_sbs_files
                from utils.file_ops import clear_readonly
                clear_readonly(self._root)
                output_dir = None
                if (self._cfg.sbsar_output_mode == "custom"
                        and self._cfg.sbsar_custom_output):
                    output_dir = Path(self._cfg.sbsar_custom_output)
                results = scan_sbs_files(
                    self._root,
                    sbsar_output_dir=output_dir,
                    progress_callback=_cb,
                )
            results = update_changed_flags(results)
        except Exception:
            results = []

        self.finished.emit(results)
