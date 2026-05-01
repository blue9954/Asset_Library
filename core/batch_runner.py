"""
core/batch_runner.py — QThread + multiprocessing.Pool 배치 처리 엔진

처리 순서 (파일 1개 기준):
  1. sbsupdater 로 SBS 버전 업그레이드
  2. sbscooker 로 SBSAR 컴파일
  3. sbsrender 로 썸네일 렌더링 (Blender 3D 또는 basecolor 2D 폴백)
  4. SHA-256 해시 저장
"""
from __future__ import annotations

import multiprocessing
import os
import traceback
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QThread, Signal

from .blender_finder import find_blender
from .config import AppConfig, get_default_hdr, get_sphere_obj
from .cooker import CookerError, cook_to_sbsar, resolve_sbsar_output_dir
from .hasher import SBSFileInfo, save_hash
from .renderer import (
    RendererError,
    export_all_textures,
    find_basecolor_in_folder,
    make_thumbnail_from_texture,
    render_thumbnail,
    thumbnail_path_for,
)
from .sd_finder import SDToolPaths
from .sd_python_exporter import export_via_sd
from .updater import UpdaterError, upgrade_sbs


# ──────────────────────────────────────────────────
# 결과 데이터
# ──────────────────────────────────────────────────
class FileStatus(Enum):
    SUCCESS      = auto()
    SKIPPED      = auto()   # 해시 미변경
    FAILED_UPDATE = auto()
    FAILED_COOK  = auto()
    FAILED_RENDER = auto()
    BLANK_REMOVED = auto()  # 불량 이미지


@dataclass
class FileResult:
    info: SBSFileInfo
    status: FileStatus
    error_msg: str = ""
    elapsed_ms: int = 0
    thumbnail_path: Path | None = None
    sbsar_path: Path | None = None

    @property
    def is_success(self) -> bool:
        return self.status == FileStatus.SUCCESS

    @property
    def tag(self) -> str:
        return {
            FileStatus.SUCCESS:       "OK",
            FileStatus.SKIPPED:       "SKIPPED",
            FileStatus.FAILED_UPDATE: "UPDATE_ERROR",
            FileStatus.FAILED_COOK:   "COOK_ERROR",
            FileStatus.FAILED_RENDER: "RENDER_ERROR",
            FileStatus.BLANK_REMOVED: "RENDER_BLANK",
        }[self.status]


@dataclass
class BatchSummary:
    total: int = 0
    success: int = 0
    skipped: int = 0
    failed: int = 0
    blank_removed: int = 0
    elapsed_seconds: float = 0.0
    results: list[FileResult] = field(default_factory=list)


# ──────────────────────────────────────────────────
# 단일 파일 처리 (서브프로세스에서 실행)
# ──────────────────────────────────────────────────
def _process_one(args: tuple) -> FileResult:
    """
    multiprocessing.Pool 워커에서 실행되는 함수.
    pickling 가능하도록 최상위에 정의합니다.
    """
    import time
    (info_dict, sd_paths_dict, cfg_dict) = args

    # dict → 객체 복원
    from .scanner import SBSFileInfo as _SBSFileInfo
    from dataclasses import fields as _fields
    from datetime import datetime

    info = _SBSFileInfo(
        sbs_path       = Path(info_dict["sbs_path"]),
        sbsar_path     = Path(info_dict["sbsar_path"]) if info_dict["sbsar_path"] else None,
        thumbnail_path = Path(info_dict["thumbnail_path"]) if info_dict["thumbnail_path"] else None,
        hash_path      = Path(info_dict["hash_path"]),
        file_size      = info_dict["file_size"],
        modified_at    = datetime.fromisoformat(info_dict["modified_at"]),
        hash_changed   = info_dict["hash_changed"],
    )
    sd = _SD(sd_paths_dict)
    cfg = _CFG(cfg_dict)

    t0 = time.monotonic()
    try:
        result = _run_pipeline(info, sd, cfg)
    except Exception as exc:
        result = FileResult(
            info=info,
            status=FileStatus.FAILED_RENDER,
            error_msg=traceback.format_exc(),
            elapsed_ms=int((time.monotonic() - t0) * 1000),
        )

    result.elapsed_ms = int((time.monotonic() - t0) * 1000)
    return result


class _SD:
    """dict → SDToolPaths 간이 복원 헬퍼 (pickling 회피)"""
    def __init__(self, d: dict):
        self.sbsrender   = Path(d["sbsrender"])
        self.sbscooker   = Path(d["sbscooker"])
        self.sbsupdater  = Path(d["sbsupdater"])
        self.sd_packages = Path(d["sd_packages"])
        self.sd_app      = Path(d["sd_app"])


class _CFG:
    """dict → AppConfig 간이 복원 헬퍼"""
    def __init__(self, d: dict):
        for k, v in d.items():
            setattr(self, k, v)


def _export_preview(
    sbs_path: Path,
    sbsar_path: Path,
    textures_dir: Path,
    sd: _SD,
    cfg: _CFG,
    resolution: int | None = None,
) -> None:
    """
    SBS 파일의 모든 출력 텍스처를 textures_dir 에 export합니다.

    우클릭 "모든 텍스쳐 내보내기..." 와 동일한 방식을 배치에 적용합니다.

    우선순위:
      1. SD Python SDK — SD 번들 Python으로 sd_export_textures.py 실행
         (구형 SBS 파일을 sbsrender 없이 직접 처리)
      2. sbsrender + 컴파일된 SBSAR — export_all_textures() 사용
         (우클릭 내보내기와 동일한 코드 경로)
    """
    resolution = resolution if resolution is not None else getattr(cfg, "thumbnail_resolution", 512)
    timeout    = getattr(cfg, "render_timeout", 120)

    # 1. SD Python SDK (SD 번들 Python 사용, 구형 SBS 완전 호환)
    if sd.sd_app.exists():
        exported = export_via_sd(
            sd_app     = sd.sd_app,
            sbs_path   = sbs_path,
            output_dir = textures_dir,
            resolution = resolution,
            timeout    = timeout,
        )
        if exported:
            return

    # 2. sbsrender + SBSAR (우클릭 내보내기와 동일한 방식)
    try:
        export_all_textures(
            sbsrender  = sd.sbsrender,
            sbsar_path = sbsar_path,
            output_dir = textures_dir,
            resolution = resolution,
            timeout    = timeout,
        )
    except (RendererError, Exception):
        pass  # 텍스처 export 실패는 전체 파이프라인을 중단하지 않음


def _try_sampler_screenshot(
    sbsar_path: Path,
    thumb_path: Path,
    cfg: _CFG,
    resolution: int,
) -> bool:
    """
    3D Sampler로 SBSAR를 열고 스크린샷을 찍습니다.
    Sampler가 설정되지 않았거나 실패하면 False를 반환합니다.
    """
    sampler_install = getattr(cfg, "sampler_install_path", "")
    if not sampler_install:
        return False
    try:
        from .sampler_finder import find_sampler_app
        from .sampler_screenshot import capture_sbsar_thumbnail
        sampler_app = find_sampler_app(sampler_install)
        if not sampler_app or not sampler_app.exists():
            return False
        load_wait = float(getattr(cfg, "sampler_load_wait", 80))
        return capture_sbsar_thumbnail(
            sampler_app = sampler_app,
            sbsar_path  = sbsar_path,
            output_path = thumb_path,
            resolution  = resolution,
            load_wait   = load_wait,
        )
    except Exception:
        return False


def _run_pipeline(info: SBSFileInfo, sd: _SD, cfg: _CFG) -> FileResult:
    """업그레이드 → 컴파일 → 렌더링 → 검증 → 해시 저장"""
    import time
    t0 = time.monotonic()

    # 1. SBS 버전 업그레이드 (실패해도 cook/render 계속 진행)
    try:
        upgrade_sbs(sd.sbsupdater, info.sbs_path, sd.sd_packages)
    except UpdaterError:
        pass

    # 2. SBSAR 컴파일
    output_dir = resolve_sbsar_output_dir(
        info.sbs_path,
        getattr(cfg, "sbsar_output_mode", "same_as_sbs"),
        getattr(cfg, "sbsar_custom_output", ""),
    )
    try:
        sbsar_path = cook_to_sbsar(sd.sbscooker, info.sbs_path, output_dir)
    except CookerError as exc:
        return FileResult(info=info, status=FileStatus.FAILED_COOK, error_msg=str(exc))

    # 출력 전 텍스처 해상도를 1024×1024로 고정
    _thumb_res = 1024

    thumb_path = thumbnail_path_for(info.sbs_path)

    # 3. 3D Sampler 스크린샷 (설정된 경우 우선 시도)
    if _try_sampler_screenshot(sbsar_path, thumb_path, cfg, _thumb_res):
        save_hash(info)
        return FileResult(
            info=info,
            status=FileStatus.SUCCESS,
            thumbnail_path=thumb_path,
            sbsar_path=sbsar_path,
        )

    # 4. preview 텍스처 export (sbsrender 폴백 경로용)
    textures_dir = info.sbs_path.parent / "Textures"
    _export_preview(info.sbs_path, sbsar_path, textures_dir, sd, cfg,
                    resolution=_thumb_res)

    # 5. 썸네일 렌더링 (sbsrender + Blender 폴백)
    blender_exe = find_blender(getattr(cfg, "blender_path", ""))
    try:
        render_thumbnail(
            sbsrender    = sd.sbsrender,
            sbsar_path   = sbsar_path,
            output_path  = thumb_path,
            resolution   = _thumb_res,
            tessellation = getattr(cfg, "tessellation", 4),
            exposure     = getattr(cfg, "exposure", 0.0),
            blender      = blender_exe,
            timeout      = getattr(cfg, "render_timeout", 10),
            textures_dir = textures_dir,
        )
    except RendererError as exc:
        # sbsrender 완전 실패 → 폴더 내 기존 텍스처로 폴백
        render_err = str(exc)
        search_dirs = {info.sbs_path.parent, sbsar_path.parent}
        fallback_tex: Path | None = None
        for d in search_dirs:
            fallback_tex = find_basecolor_in_folder(d)
            if fallback_tex:
                break
        if fallback_tex:
            try:
                make_thumbnail_from_texture(
                    fallback_tex, thumb_path,
                    _thumb_res,
                )
            except Exception:
                return FileResult(info=info, status=FileStatus.FAILED_RENDER,
                                  error_msg=render_err, sbsar_path=sbsar_path)
        else:
            return FileResult(info=info, status=FileStatus.FAILED_RENDER,
                              error_msg=render_err, sbsar_path=sbsar_path)

    # 6. 해시 저장
    save_hash(info)

    return FileResult(
        info=info,
        status=FileStatus.SUCCESS,
        thumbnail_path=thumb_path,
        sbsar_path=sbsar_path,
    )


# ──────────────────────────────────────────────────
# QThread 배치 러너
# ──────────────────────────────────────────────────
class BatchRunner(QThread):
    """
    백그라운드 스레드에서 multiprocessing.Pool 로 배치 처리를 실행합니다.

    Signals
    -------
    progress_updated(current, total, filename)
    file_completed(FileResult)
    batch_finished(BatchSummary)
    """
    progress_updated = Signal(int, int, str)
    file_completed   = Signal(object)   # FileResult
    batch_finished   = Signal(object)   # BatchSummary

    def __init__(
        self,
        infos: list[SBSFileInfo],
        sd_paths: SDToolPaths,
        cfg: AppConfig,
        changed_only: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self._infos        = infos
        self._sd_paths     = sd_paths
        self._cfg          = cfg
        self._changed_only = changed_only
        self._cancel       = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        import time
        t0 = time.monotonic()
        summary = BatchSummary(total=len(self._infos))

        # 처리 대상 필터링: 해시 변경 또는 썸네일 없음(복사 폴더 포함)
        targets = [
            info for info in self._infos
            if not self._changed_only or info.hash_changed or not info.has_thumbnail
        ]
        summary.skipped = len(self._infos) - len(targets)

        # pickling 을 위해 dict 로 변환
        sd_dict = {
            "sbsrender":   str(self._sd_paths.sbsrender),
            "sbscooker":   str(self._sd_paths.sbscooker),
            "sbsupdater":  str(self._sd_paths.sbsupdater),
            "sd_packages": str(self._sd_paths.sd_packages),
            "sd_app":      str(self._sd_paths.sd_app),
        }
        cfg_dict = self._cfg.to_dict()

        worker_count = self._cfg.worker_count or max(1, os.cpu_count() // 2)
        pool_size = min(worker_count, len(targets)) if targets else 1

        def _info_to_dict(info: SBSFileInfo) -> dict:
            return {
                "sbs_path":       str(info.sbs_path),
                "sbsar_path":     str(info.sbsar_path) if info.sbsar_path else None,
                "thumbnail_path": str(info.thumbnail_path) if info.thumbnail_path else None,
                "hash_path":      str(info.hash_path),
                "file_size":      info.file_size,
                "modified_at":    info.modified_at.isoformat(),
                "hash_changed":   info.hash_changed,
            }

        args_list = [(_info_to_dict(info), sd_dict, cfg_dict) for info in targets]

        with multiprocessing.Pool(processes=pool_size) as pool:
            async_results = [pool.apply_async(_process_one, (args,)) for args in args_list]

            for i, (ar, info) in enumerate(zip(async_results, targets)):
                if self._cancel:
                    pool.terminate()
                    break

                self.progress_updated.emit(i + 1, len(targets), info.sbs_path.name)
                try:
                    result: FileResult = ar.get(timeout=300)
                except multiprocessing.TimeoutError:
                    result = FileResult(
                        info=info,
                        status=FileStatus.FAILED_RENDER,
                        error_msg="워커 타임아웃 (300s)",
                    )
                except Exception as exc:
                    result = FileResult(
                        info=info,
                        status=FileStatus.FAILED_RENDER,
                        error_msg=str(exc),
                    )

                summary.results.append(result)
                if result.status == FileStatus.SUCCESS:
                    summary.success += 1
                elif result.status == FileStatus.BLANK_REMOVED:
                    summary.blank_removed += 1
                else:
                    summary.failed += 1

                self.file_completed.emit(result)

        summary.elapsed_seconds = time.monotonic() - t0
        self.batch_finished.emit(summary)
