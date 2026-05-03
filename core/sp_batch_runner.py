"""
core/sp_batch_runner.py — QThread + multiprocessing.Pool SP 배치 처리 엔진

SD 파이프라인(sbsupdater → sbscooker → sbsrender)과 달리
SP 파이프라인은 ZIP 파싱 중심입니다.

처리 순서 (파일 1개 기준):
  1. SHA-256 해시 확인 → 미변경 + 썸네일 있음이면 SKIPPED
  2. SPP ZIP 내장 썸네일 추출 → 이미지 검증 → 해시 저장 → SUCCESS
  3. 인접 Textures/ 폴더에서 PBR 텍스처 수집
     → Blender 3D Sphere 또는 BaseColor 2D 폴백 → 검증 → 해시 → SUCCESS
  4. SPP ZIP 내 linked-resources 에서 텍스처 추출 → 3과 동일
  5. SP Python API export 시도 (headless 미지원 시 빈 결과) → 3과 동일
  6. FAILED_RENDER
"""
from __future__ import annotations

import multiprocessing
import os
import tempfile
import traceback
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from .blender_finder import find_blender
from .blender_renderer import BlenderRendererError, PBRTextures, collect_pbr_textures, render_sphere
from .config import AppConfig
from .hasher import save_hash, update_changed_flags
from .image_validator import validate_and_remove
from .renderer import _save_as_thumbnail, find_basecolor_in_folder
from .sp_finder import SPToolPaths
from .sp_scanner import SPPFileInfo


# ──────────────────────────────────────────────────
# 결과 데이터
# ──────────────────────────────────────────────────
class SPFileStatus(Enum):
    SUCCESS             = auto()
    SKIPPED             = auto()   # 해시 미변경
    EXTRACTED_FROM_ZIP  = auto()   # SPP 내장 썸네일 추출 성공
    TEXTURE_FALLBACK    = auto()   # 인접 Textures/ 폴더 폴백 성공
    FAILED_RENDER       = auto()
    BLANK_REMOVED       = auto()   # 불량 이미지


@dataclass
class SPFileResult:
    info:           SPPFileInfo
    status:         SPFileStatus
    error_msg:      str          = ""
    elapsed_ms:     int          = 0
    thumbnail_path: Path | None  = None

    @property
    def is_success(self) -> bool:
        return self.status in (
            SPFileStatus.SUCCESS,
            SPFileStatus.EXTRACTED_FROM_ZIP,
            SPFileStatus.TEXTURE_FALLBACK,
        )

    @property
    def tag(self) -> str:
        return {
            SPFileStatus.SUCCESS:            "OK",
            SPFileStatus.SKIPPED:            "SKIPPED",
            SPFileStatus.EXTRACTED_FROM_ZIP: "ZIP_THUMB",
            SPFileStatus.TEXTURE_FALLBACK:   "TEX_FALLBACK",
            SPFileStatus.FAILED_RENDER:      "RENDER_ERROR",
            SPFileStatus.BLANK_REMOVED:      "RENDER_BLANK",
        }[self.status]


@dataclass
class SPBatchSummary:
    total:            int   = 0
    success:          int   = 0
    skipped:          int   = 0
    failed:           int   = 0
    blank_removed:    int   = 0
    elapsed_seconds:  float = 0.0
    results:          list[SPFileResult] = field(default_factory=list)


# ──────────────────────────────────────────────────
# dict 복원 헬퍼 (pickling 회피)
# ──────────────────────────────────────────────────
class _CFG:
    def __init__(self, d: dict):
        for k, v in d.items():
            setattr(self, k, v)


def _info_to_dict(info: SPPFileInfo) -> dict:
    return {
        "spp_path":       str(info.spp_path),
        "thumbnail_path": str(info.thumbnail_path) if info.thumbnail_path else None,
        "hash_path":      str(info.hash_path),
        "textures_dir":   str(info.textures_dir) if info.textures_dir else None,
        "file_size":      info.file_size,
        "modified_at":    info.modified_at.isoformat(),
        "hash_changed":   info.hash_changed,
        "texture_sets":   info.texture_sets,
    }


def _dict_to_info(d: dict) -> SPPFileInfo:
    from datetime import datetime
    return SPPFileInfo(
        spp_path       = Path(d["spp_path"]),
        thumbnail_path = Path(d["thumbnail_path"]) if d["thumbnail_path"] else None,
        hash_path      = Path(d["hash_path"]),
        textures_dir   = Path(d["textures_dir"]) if d["textures_dir"] else None,
        file_size      = d["file_size"],
        modified_at    = datetime.fromisoformat(d["modified_at"]),
        hash_changed   = d["hash_changed"],
        texture_sets   = d.get("texture_sets", []),
    )


# ──────────────────────────────────────────────────
# 썸네일 생성 헬퍼
# ──────────────────────────────────────────────────
def _thumb_path_for(info: SPPFileInfo) -> Path:
    thumb_dir = info.spp_path.parent / "thumbnail"
    thumb_dir.mkdir(exist_ok=True)
    return thumb_dir / f"{info.stem}.spp_preview.png"


def _render_from_textures(
    textures_dir: Path,
    thumb_path: Path,
    cfg: _CFG,
    blender: Path | None,
) -> bool:
    """
    textures_dir의 PBR 텍스처로 썸네일을 생성합니다.
    성공 시 True, 실패 시 False.
    """
    textures = collect_pbr_textures(textures_dir)
    if not textures.has_any():
        return False

    resolution = getattr(cfg, "thumbnail_resolution", 512)
    exposure   = getattr(cfg, "exposure", 0.0)
    timeout    = getattr(cfg, "render_timeout", 120)

    # Blender 3D Sphere 시도
    if blender is not None:
        try:
            render_sphere(
                blender      = blender,
                textures     = textures,
                output_path  = thumb_path,
                resolution   = resolution,
                exposure     = exposure,
                timeout      = timeout * 3,
            )
            return thumb_path.exists()
        except BlenderRendererError:
            pass

    # BaseColor 2D 폴백
    if textures.basecolor is not None:
        try:
            _save_as_thumbnail(textures.basecolor, thumb_path, resolution)
            return thumb_path.exists()
        except Exception:
            pass

    # 어떤 텍스처든 첫 번째 파일로 폴백
    fallback = find_basecolor_in_folder(textures_dir)
    if fallback:
        try:
            _save_as_thumbnail(fallback, thumb_path, resolution)
            return thumb_path.exists()
        except Exception:
            pass

    return False


# ──────────────────────────────────────────────────
# 단일 파일 처리 (서브프로세스에서 실행)
# ──────────────────────────────────────────────────
def _process_one(args: tuple) -> SPFileResult:
    """multiprocessing.Pool 워커에서 실행됩니다. (Phase 1: ZIP 추출 + 텍스처 폴백)"""
    import time
    from .spp_extractor import extract_embedded_thumbnail, extract_textures_from_spp
    from .image_validator import validate_and_remove

    (info_dict, _sp_dict, cfg_dict) = args
    info = _dict_to_info(info_dict)
    cfg  = _CFG(cfg_dict)

    blender      = find_blender(getattr(cfg, "blender_path", ""))
    resolution   = getattr(cfg, "thumbnail_resolution", 512)
    thumb_path   = _thumb_path_for(info)

    t0 = time.monotonic()
    try:
        result = _run_sp_pipeline(
            info, cfg, blender, thumb_path, resolution,
            extract_embedded_thumbnail, extract_textures_from_spp,
            validate_and_remove,
        )
    except Exception:
        result = SPFileResult(
            info      = info,
            status    = SPFileStatus.FAILED_RENDER,
            error_msg = traceback.format_exc(),
        )

    result.elapsed_ms = int((time.monotonic() - t0) * 1000)
    return result


def _run_sp_pipeline(
    info, cfg, blender, thumb_path, resolution,
    extract_embedded_thumbnail, extract_textures_from_spp,
    validate_and_remove,
) -> SPFileResult:
    """ZIP 추출(①②③) 파이프라인. SP 실행(④)은 Phase 2(QThread)에서 수행."""

    validate_images = getattr(cfg, "validate_images", True)

    def _validate_thumb(thumb: Path, status: SPFileStatus) -> SPFileResult:
        if validate_images:
            q = validate_and_remove(thumb, info.hash_path)
            from .image_validator import ImageQuality
            if q != ImageQuality.OK:
                return SPFileResult(info=info, status=SPFileStatus.BLANK_REMOVED,
                                    error_msg=f"불량 이미지({q.name})")
        save_hash(info)
        return SPFileResult(info=info, status=status, thumbnail_path=thumb)

    # ── ① SPP 내장 썸네일 추출 ────────────────────
    if extract_embedded_thumbnail(info.spp_path, thumb_path):
        return _validate_thumb(thumb_path, SPFileStatus.EXTRACTED_FROM_ZIP)

    # ── ② 인접 Textures/ 폴더 ────────────────────
    if info.textures_dir and info.textures_dir.is_dir():
        if _render_from_textures(info.textures_dir, thumb_path, cfg, blender):
            return _validate_thumb(thumb_path, SPFileStatus.TEXTURE_FALLBACK)

    # ── ③ SPP ZIP 내부 텍스처 추출 ───────────────
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        if extract_textures_from_spp(info.spp_path, tmp_dir):
            if _render_from_textures(tmp_dir, thumb_path, cfg, blender):
                return _validate_thumb(thumb_path, SPFileStatus.TEXTURE_FALLBACK)

    return SPFileResult(
        info      = info,
        status    = SPFileStatus.FAILED_RENDER,
        error_msg = "ZIP 내 썸네일·텍스처 없음 — Phase 2(SP)에서 재시도 예정",
    )


# ──────────────────────────────────────────────────
# QThread 배치 러너
# ──────────────────────────────────────────────────
class SPBatchRunner(QThread):
    """
    백그라운드 스레드에서 multiprocessing.Pool 로 SP 배치 처리를 실행합니다.

    Signals
    -------
    progress_updated(current, total, filename)
    file_completed(SPFileResult)
    batch_finished(SPBatchSummary)
    """
    progress_updated = Signal(int, int, str)
    file_completed   = Signal(object)   # SPFileResult
    batch_finished   = Signal(object)   # SPBatchSummary

    def __init__(
        self,
        infos:        list[SPPFileInfo],
        sp_paths:     SPToolPaths | None,
        cfg:          AppConfig,
        changed_only: bool = True,
        save_project: bool = True,
        capture_wait: float | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._infos        = infos
        self._sp_paths     = sp_paths
        self._cfg          = cfg
        self._changed_only = changed_only
        self._save_project = save_project
        self._capture_wait = capture_wait
        self._cancel       = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        import time
        t0 = time.monotonic()
        summary = SPBatchSummary(total=len(self._infos))

        targets = [
            info for info in self._infos
            if not self._changed_only or info.hash_changed or not info.has_thumbnail
        ]
        summary.skipped = len(self._infos) - len(targets)

        cfg_dict = self._cfg.to_dict()
        worker_count = self._cfg.worker_count or max(1, os.cpu_count() // 2)
        pool_size    = min(worker_count, len(targets)) if targets else 1

        # pool 워커에서는 SP 실행을 건너뜀 (Phase 2에서 QThread 컨텍스트로 실행)
        args_list = [(_info_to_dict(info), {}, cfg_dict) for info in targets]

        # ── Phase 1: ZIP 추출 + 텍스처 폴백 ──────────────────────────────────
        phase1_results: list[SPFileResult] = []

        with multiprocessing.Pool(processes=pool_size) as pool:
            async_results = [pool.apply_async(_process_one, (args,)) for args in args_list]

            for i, (ar, info) in enumerate(zip(async_results, targets)):
                if self._cancel:
                    pool.terminate()
                    break

                self.progress_updated.emit(i + 1, len(targets), info.spp_path.name)
                try:
                    result: SPFileResult = ar.get(timeout=300)
                except multiprocessing.TimeoutError:
                    result = SPFileResult(
                        info      = info,
                        status    = SPFileStatus.FAILED_RENDER,
                        error_msg = "워커 타임아웃 (300s)",
                    )
                except Exception as exc:
                    result = SPFileResult(
                        info      = info,
                        status    = SPFileStatus.FAILED_RENDER,
                        error_msg = str(exc),
                    )
                phase1_results.append(result)

        if self._cancel:
            summary.elapsed_seconds = time.monotonic() - t0
            self.batch_finished.emit(summary)
            return

        # ── Phase 2: SP 헤드리스 뷰포트 캡처 (실패한 파일만) ─────────────────
        final_results: list[SPFileResult] = list(phase1_results)
        failed_items = [(i, r) for i, r in enumerate(phase1_results)
                        if r.status == SPFileStatus.FAILED_RENDER
                        and "autosave" not in r.info.spp_path.name.lower()]

        # ── Phase 2: SP 열기 → 저장 → ZIP 썸네일 추출 (파일별 순차) ─────────────
        # SP를 열어 Ctrl+S 로 저장하면 SP가 ZIP 내 thumbnail.png 를 자동 생성합니다.
        # 저장 후 extract_embedded_thumbnail 로 해당 이미지를 추출합니다.
        # 스크린샷 캡처 없이 SP 자체 썸네일 생성 메커니즘을 활용합니다.
        if failed_items and (not self._sp_paths or not self._sp_paths.has_app()):
            # SP 미설정 — Phase 2 건너뜀. 각 파일 오류 메시지를 명확하게 업데이트
            sp_err = (
                "SP 경로 미설정" if not self._sp_paths
                else f"SP 실행 파일 없음: {self._sp_paths.sp_app}"
            )
            for i, r in failed_items:
                final_results[i] = SPFileResult(
                    info      = r.info,
                    status    = SPFileStatus.FAILED_RENDER,
                    error_msg = f"ZIP 내 썸네일 없음 + {sp_err}",
                )

        if failed_items and self._sp_paths and self._sp_paths.has_app():
            from .sp_screenshot  import open_and_save_spp
            from .spp_extractor  import extract_embedded_thumbnail

            n_phase1 = len(phase1_results)
            n_phase2 = len(failed_items)
            # SP 시작(~60s) + 구버전 프로젝트 변환·로딩(~60s) + 뷰포트 렌더링(~30s)
            # 최소 90초 보장 — 짧으면 뷰포트 미완성 상태에서 저장되어 썸네일이 공백이 됨
            load_wait       = float(self._capture_wait) if self._capture_wait is not None else max(90, self._cfg.render_timeout)
            validate_images = getattr(self._cfg, "validate_images", True)

            for seq, (i, r) in enumerate(failed_items):
                if self._cancel:
                    break

                thumb_path = _thumb_path_for(r.info)
                self.progress_updated.emit(
                    n_phase1 + seq + 1,
                    n_phase1 + n_phase2,
                    r.info.spp_path.name,
                )

                # SP 열기 → 렌더링 대기 → 스크린샷 → Ctrl+S 저장 → 종료
                saved = open_and_save_spp(
                    sp_app_path    = self._sp_paths.sp_app,
                    spp_path       = r.info.spp_path,
                    out_path       = thumb_path,                    # 스크린샷 저장 경로
                    resolution     = self._cfg.thumbnail_resolution,
                    window_timeout = 120,
                    load_wait      = float(load_wait),
                    dialog_dismiss_secs = 1.0 if not self._save_project else 10,
                    save_project   = self._save_project,
                    project_title_timeout = 3.0 if not self._save_project else 120,
                )

                if not saved:
                    final_results[i] = SPFileResult(
                        info      = r.info,
                        status    = SPFileStatus.FAILED_RENDER,
                        error_msg = "SP 실행 실패 (창 미표시 또는 타임아웃)",
                    )
                    continue

                # ① 스크린샷이 없으면 ZIP 썸네일로 폴백
                if not thumb_path.exists():
                    extract_embedded_thumbnail(r.info.spp_path, thumb_path)

                # ② 그래도 없으면 실패
                if not thumb_path.exists():
                    final_results[i] = SPFileResult(
                        info      = r.info,
                        status    = SPFileStatus.FAILED_RENDER,
                        error_msg = "SP 스크린샷·ZIP 썸네일 모두 생성 실패",
                    )
                    continue

                # SP 뷰포트 스크린샷은 검증 없이 바로 등록합니다.
                # (로딩 중·단색 배경 등이라도 사용자가 직접 보는 화면이므로 그대로 등록)
                save_hash(r.info)
                final_results[i] = SPFileResult(
                    info           = r.info,
                    status         = SPFileStatus.SUCCESS,
                    thumbnail_path = thumb_path,
                )

        # ── 결과 집계 및 시그널 발송 ──────────────────────────────────────────
        for result in final_results:
            summary.results.append(result)
            if result.is_success:
                summary.success += 1
            elif result.status == SPFileStatus.BLANK_REMOVED:
                summary.blank_removed += 1
            else:
                summary.failed += 1
            self.file_completed.emit(result)

        summary.elapsed_seconds = time.monotonic() - t0
        self.batch_finished.emit(summary)
