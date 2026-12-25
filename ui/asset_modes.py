"""
ui/asset_modes.py — 파일 형식(모드)별 표시 정보와 스캔 함수 등록부

모드별 라벨·확장자·메시지를 한 곳에서 관리합니다. 새 형식은 MODES 에 추가하고
MainWindow._create_runner() 와 FolderTreePanel 의 검색 버튼에 연결합니다.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from core import (
    blender_scanner, fbx_scanner, hip_scanner, jpg_scanner, psd_scanner,
)
from core.config import AppConfig
from core.scanner import scan_sbs_files
from core.sp_scanner import scan_spp_files

ALL_MODE  = "ALL"
ALL_LABEL = "전체"
ALL_COLOR = "#a5d6a7"

_EMPTY_HINT = (
    "\n\n이미 썸네일이 있는 파일은 건너뜁니다.\n"
    "다시 생성하려면 '해시 초기화'를 실행하세요."
)


def _scan_sbs(root: Path, cfg: AppConfig, progress_callback) -> list:
    from utils.file_ops import clear_readonly
    clear_readonly(root)
    output_dir = None
    if cfg.sbsar_output_mode == "custom" and cfg.sbsar_custom_output:
        output_dir = Path(cfg.sbsar_custom_output)
    return scan_sbs_files(root, sbsar_output_dir=output_dir, progress_callback=progress_callback)


def _simple_scan(scan_fn) -> Callable:
    return lambda root, _cfg, cb: scan_fn(root, progress_callback=cb)


@dataclass(frozen=True)
class AssetMode:
    key:              str
    file_type:        str                 # info.file_type 과 동일 (화면 표시용으로도 사용)
    color:            str                 # 툴바 모드 라벨 색
    extensions:       tuple[str, ...]
    scan:             Callable            # (root, cfg, progress_callback) -> list
    empty_message:    str                 # 처리 대상이 없을 때
    regenerate_hint:  str                 # 해시 초기화 후 재생성 방식 안내
    needs_wait:       bool = False        # GUI 스크린샷 대기 시간 선택 필요


# 순서 = 전체 모드의 스캔·처리 순서
MODES: dict[str, AssetMode] = {m.key: m for m in (
    AssetMode("SP", "SPP", "#ffb74d", (".spp",), _simple_scan(scan_spp_files),
              "처리할 SPP 파일이 없습니다." + _EMPTY_HINT,
              "SP에서 새로 캡처합니다.", needs_wait=True),
    AssetMode("SD", "SBS", "#4fc3f7", (".sbs",), _scan_sbs,
              "변경된 파일이 없습니다.\n'전체 재렌더링'을 원하시면 해시를 초기화하세요.",
              "전체 파일을 다시 렌더링합니다."),
    AssetMode("BLENDER", "BLEND", "#e87d0d", blender_scanner.EXTENSIONS,
              _simple_scan(blender_scanner.scan_blend_files),
              "처리할 .blend 파일이 없습니다." + _EMPTY_HINT,
              "Blend 파일에서 새로 추출합니다."),
    AssetMode("PSD", "PSD", "#ce93d8", psd_scanner.EXTENSIONS,
              _simple_scan(psd_scanner.scan_psd_files),
              "처리할 PSD 파일이 없습니다." + _EMPTY_HINT,
              "PSD에서 새로 추출합니다."),
    AssetMode("JPG", "JPG", "#fff176", jpg_scanner.EXTENSIONS,
              _simple_scan(jpg_scanner.scan_jpg_files),
              "처리할 JPG 파일이 없습니다." + _EMPTY_HINT,
              "JPG에서 새로 추출합니다."),
    AssetMode("FBX", "FBX", "#90caf9", fbx_scanner.EXTENSIONS,
              _simple_scan(fbx_scanner.scan_fbx_files),
              "처리할 FBX 파일이 없습니다." + _EMPTY_HINT,
              "Blender로 재렌더링합니다.", needs_wait=True),
    AssetMode("HIP", "HIP", "#ef9a9a", hip_scanner.EXTENSIONS,
              _simple_scan(hip_scanner.scan_hip_files),
              "처리할 HIP 파일이 없습니다." + _EMPTY_HINT,
              "Houdini로 재렌더링합니다.", needs_wait=True),
)}


def mode_for_path(path: Path) -> AssetMode | None:
    """파일 확장자에 해당하는 모드. 지원하지 않는 형식이면 None."""
    suffix = path.suffix.lower()
    return next((m for m in MODES.values() if suffix in m.extensions), None)
