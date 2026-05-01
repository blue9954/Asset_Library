"""
core/sbs_renderer.py — SBS 파일 전용 폴백 체인 렌더러 + 실패 원인 분류기

폴백 순서:
  1. 기본 sbsrender 렌더링 (outputsize 옵션 없음)
  2. XML 파싱 → graphoutput identifier 감지 → --input-graph-output 각각 재시도
  3. 레거시 출력 이름 브루트포스 → --input-graph-output 각각 재시도
  4. --set-value $outputsize@{log2},{log2} 강제 추가 후 재시도
"""
from __future__ import annotations

import logging
import math
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────
# 실패 원인 분류
# ──────────────────────────────────────────────────

class FailureReason(Enum):
    NO_OUTPUT_NODE     = auto()   # graphoutput 노드 자체가 없음 — 수작업 필요
    MISSING_DEPENDENCY = auto()   # 외부 비트맵/sbs 참조 경로 없음 — 일부 자동 해결 가능
    XML_CORRUPT        = auto()   # XML 파싱 실패 또는 바이너리 손상 — 수작업 필요
    TIMEOUT            = auto()   # 렌더링 30초 초과 — 재시도 가능
    UNKNOWN            = auto()   # 원인 불명


@dataclass
class SBSAnalysisResult:
    path:           str
    can_render:     bool
    failure_reason: FailureReason | None = None
    outputs_found:  list[str]            = field(default_factory=list)
    missing_deps:   list[str]            = field(default_factory=list)


# ──────────────────────────────────────────────────
# 상수
# ──────────────────────────────────────────────────

_LEGACY_OUTPUT_NAMES: list[str] = [
    "basecolor", "base_color", "base color", "diffuse", "albedo",
    "color", "result", "output", "ambientocclusion", "normal",
    "roughness", "height",
]

_DEP_EXTENSIONS = (".sbs", ".sbsar", ".png", ".jpg", ".jpeg",
                   ".tif", ".tiff", ".exr", ".bmp", ".tga")


# ──────────────────────────────────────────────────
# 내부 헬퍼
# ──────────────────────────────────────────────────

def get_sbs_outputs(sbs_path: str | Path) -> list[str]:
    """
    SBS XML에서 graphoutput 노드의 identifier 목록을 반환합니다.
    파싱 실패 또는 파일 없음 시 빈 리스트를 반환합니다.
    """
    try:
        root = ET.parse(str(sbs_path)).getroot()
        return [
            elem.get("identifier")
            for elem in root.iter("graphoutput")
            if elem.get("identifier")
        ]
    except ET.ParseError as exc:
        logger.debug("SBS XML 파싱 실패 (%s): %s", sbs_path, exc)
        return []
    except OSError as exc:
        logger.debug("SBS 파일 읽기 실패 (%s): %s", sbs_path, exc)
        return []


def _get_sbs_dependencies(sbs_path: str | Path) -> list[str]:
    """SBS XML에서 외부 의존성 경로 목록을 추출합니다."""
    try:
        root = ET.parse(str(sbs_path)).getroot()
        deps: list[str] = []
        for elem in root.iter():
            for attr in ("filename", "fileAbsPath"):
                val = elem.get(attr)
                if val and val.lower().endswith(_DEP_EXTENSIONS):
                    deps.append(val)
                    break
        return list(dict.fromkeys(deps))   # 순서 보존 중복 제거
    except Exception:
        return []


def _pick_any_png(output_dir: Path) -> Path | None:
    """output_dir에서 크기가 0보다 큰 첫 번째 PNG를 반환합니다."""
    for f in sorted(output_dir.glob("*.png")):
        try:
            if f.stat().st_size > 0:
                return f
        except OSError:
            continue
    return None


def _try_render(
    cmd: list[str],
    output_dir: Path,
    timeout: int = 30,
) -> tuple[bool, str]:
    """
    단일 sbsrender 명령을 실행합니다.

    returncode가 아닌 실제 파일 생성 여부로 성공을 판단합니다.

    Returns
    -------
    (True, "")             성공
    (False, 실패원인 str)  실패
    """
    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        logger.debug("sbsrender timeout: %s", " ".join(cmd[:4]))
        return False, "timeout"
    except OSError as exc:
        return False, f"os_error: {exc}"

    if _pick_any_png(output_dir) is not None:
        return True, ""

    stderr = (result.stderr or result.stdout or "").strip()
    return False, stderr or f"returncode={result.returncode}, no output files"


def _build_cmd(
    sbsrender_path: str | Path,
    sbs_path:       Path,
    output_dir:     Path,
    size:           int,
    output_name:    str  = "",
    force_size:     bool = False,
) -> list[str]:
    """sbsrender render 명령 리스트를 구성합니다."""
    cmd = [
        str(sbsrender_path), "render",
        "--inputs",        str(sbs_path),
        "--output-path",   str(output_dir),
        "--output-format", "png",
    ]
    if force_size:
        log2 = max(1, round(math.log2(size))) if size > 0 else 9
        cmd += ["--set-value", f"$outputsize@{log2},{log2}"]
    if output_name:
        cmd += ["--input-graph-output", output_name]
    return cmd


# ──────────────────────────────────────────────────
# 공개 API — 폴백 체인 렌더러
# ──────────────────────────────────────────────────

def render_thumbnail_with_fallback(
    sbs_path:       str | Path,
    output_dir:     str | Path,
    sbsrender_path: str | Path,
    size:           int = 256,
    timeout:        int = 30,
) -> tuple[bool, str]:
    """
    SBS 파일 → PNG 썸네일 생성 (다단계 폴백 체인).

    성공 시 PNG가 output_dir에 저장됩니다.

    Parameters
    ----------
    sbs_path       : 렌더링할 .sbs 파일 경로
    output_dir     : PNG 출력 폴더 (없으면 생성)
    sbsrender_path : sbsrender 실행 파일 경로
    size           : 출력 해상도 (정사각형 픽셀), force_size 단계에서 사용
    timeout        : subprocess 타임아웃 (초)

    Returns
    -------
    (True, "")              성공
    (False, 실패원인 str)   모든 폴백 실패
    """
    sbs_path   = Path(sbs_path)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    last_reason = "unknown"

    def _attempt(output_name: str = "", force_size: bool = False) -> bool:
        nonlocal last_reason
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cmd = _build_cmd(sbsrender_path, sbs_path, tmp_dir, size,
                             output_name, force_size)
            ok, reason = _try_render(cmd, tmp_dir, timeout)
            if ok:
                best = _pick_any_png(tmp_dir)
                if best:
                    shutil.copy2(best, output_dir / best.name)
                    return True
            last_reason = reason
        return False

    # ── 1단계: 기본 렌더 (outputsize 옵션 없음) ─────────
    if _attempt():
        logger.debug("1단계 성공: %s", sbs_path.name)
        return True, ""
    logger.debug("1단계 실패 (%s): %s", sbs_path.name, last_reason)

    # ── 2단계: XML graphoutput identifier 자동 감지 ─────
    xml_outputs = get_sbs_outputs(sbs_path)
    for ident in xml_outputs:
        if _attempt(output_name=ident):
            logger.debug("2단계 성공 (identifier=%s): %s", ident, sbs_path.name)
            return True, ""
    if xml_outputs:
        logger.debug("2단계 전체 실패: %s", sbs_path.name)

    # ── 3단계: 레거시 이름 브루트포스 ───────────────────
    for name in _LEGACY_OUTPUT_NAMES:
        if _attempt(output_name=name):
            logger.debug("3단계 성공 (name=%s): %s", name, sbs_path.name)
            return True, ""
    logger.debug("3단계 전체 실패: %s", sbs_path.name)

    # ── 4단계: --set-value $outputsize 강제 추가 재시도 ─
    if _attempt(force_size=True):
        logger.debug("4단계 성공 (force_size=%dpx): %s", size, sbs_path.name)
        return True, ""
    logger.debug("4단계 실패: %s", sbs_path.name)

    return False, last_reason


# ──────────────────────────────────────────────────
# 공개 API — 실패 원인 분류기
# ──────────────────────────────────────────────────

def analyze_failed_sbs(
    sbs_path: str | Path,
    stderr:   str = "",
) -> SBSAnalysisResult:
    """
    실패한 SBS 파일을 분석해 FailureReason을 분류합니다.

    Parameters
    ----------
    sbs_path : 분석할 .sbs 파일 경로
    stderr   : render_thumbnail_with_fallback이 반환한 실패 원인 문자열

    Returns
    -------
    SBSAnalysisResult
    """
    sbs_path = Path(sbs_path)
    path_str = str(sbs_path)

    # XML 파싱 가능 여부 확인
    try:
        root = ET.parse(str(sbs_path)).getroot()
    except (ET.ParseError, OSError):
        return SBSAnalysisResult(
            path=path_str,
            can_render=False,
            failure_reason=FailureReason.XML_CORRUPT,
        )

    # graphoutput 수집
    outputs = [
        elem.get("identifier")
        for elem in root.iter("graphoutput")
        if elem.get("identifier")
    ]

    # 타임아웃 판별
    if "timeout" in stderr.lower():
        return SBSAnalysisResult(
            path=path_str,
            can_render=False,
            failure_reason=FailureReason.TIMEOUT,
            outputs_found=outputs,
        )

    # 출력 노드 없음
    if not outputs:
        return SBSAnalysisResult(
            path=path_str,
            can_render=False,
            failure_reason=FailureReason.NO_OUTPUT_NODE,
        )

    # 누락 의존성 확인 (XML 경로 + stderr 힌트)
    deps = _get_sbs_dependencies(sbs_path)
    missing: list[str] = []
    for dep in deps:
        dep_path = Path(dep)
        if not dep_path.is_absolute():
            dep_path = sbs_path.parent / dep_path
        if not dep_path.exists():
            missing.append(dep)

    _DEP_HINTS = ("missing", "not found", "cannot find", "dependency", "누락")
    has_dep_hint = any(k in stderr.lower() for k in _DEP_HINTS)

    if missing or has_dep_hint:
        return SBSAnalysisResult(
            path=path_str,
            can_render=False,
            failure_reason=FailureReason.MISSING_DEPENDENCY,
            outputs_found=outputs,
            missing_deps=missing,
        )

    return SBSAnalysisResult(
        path=path_str,
        can_render=False,
        failure_reason=FailureReason.UNKNOWN,
        outputs_found=outputs,
    )


def generate_failure_report(
    results: list[SBSAnalysisResult],
) -> dict[FailureReason, list[SBSAnalysisResult]]:
    """
    SBSAnalysisResult 목록을 FailureReason별로 그룹핑합니다.

    빈 카테고리는 포함하지 않습니다.

    Returns
    -------
    dict[FailureReason, list[SBSAnalysisResult]]
        UI에서 원인별 목록 표시에 사용
    """
    report: dict[FailureReason, list[SBSAnalysisResult]] = {}
    for result in results:
        key = result.failure_reason if result.failure_reason is not None else FailureReason.UNKNOWN
        report.setdefault(key, []).append(result)
    return report
