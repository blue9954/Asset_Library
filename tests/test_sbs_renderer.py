"""
tests/test_sbs_renderer.py — sbs_renderer 단위 테스트
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.sbs_renderer import (
    FailureReason,
    SBSAnalysisResult,
    analyze_failed_sbs,
    generate_failure_report,
    get_sbs_outputs,
    render_thumbnail_with_fallback,
)


# ──────────────────────────────────────────────────
# 테스트 픽스처용 SBS XML 문자열
# ──────────────────────────────────────────────────

_SBS_WITH_OUTPUTS = """\
<?xml version="1.0" encoding="UTF-8"?>
<package formatversion="1">
  <content>
    <graph identifier="Material" uid="1">
      <graphoutputs>
        <graphoutput identifier="baseColor" uid="100"/>
        <graphoutput identifier="normal" uid="101"/>
        <graphoutput identifier="roughness" uid="102"/>
      </graphoutputs>
    </graph>
  </content>
</package>
"""

_SBS_NO_OUTPUTS = """\
<?xml version="1.0" encoding="UTF-8"?>
<package formatversion="1">
  <content>
    <graph identifier="EmptyMaterial" uid="2">
    </graph>
  </content>
</package>
"""

_SBS_WITH_DEP = """\
<?xml version="1.0" encoding="UTF-8"?>
<package formatversion="1">
  <content>
    <graph uid="3">
      <graphoutputs>
        <graphoutput identifier="baseColor" uid="200"/>
      </graphoutputs>
      <resources>
        <resource uid="300" filename="textures/missing_texture.png"/>
      </resources>
    </graph>
  </content>
</package>
"""


# ──────────────────────────────────────────────────
# 공통 테스트 유틸
# ──────────────────────────────────────────────────

def _write_fake_png(path: Path) -> None:
    """크기가 0보다 큰 가짜 파일을 생성합니다 (내용은 PNG가 아니어도 무방)."""
    path.write_bytes(b"FAKEPNG:" + path.name.encode())


def _fake_run_create_png(png_name: str = "output_baseColor.png"):
    """--output-path 폴더에 PNG를 생성하는 subprocess.run fake를 반환합니다."""
    def _inner(cmd, **kwargs):
        out_dir = Path(cmd[cmd.index("--output-path") + 1])
        _write_fake_png(out_dir / png_name)
        return MagicMock(returncode=0, stderr="", stdout="")
    return _inner


def _fake_run_no_output(cmd, **kwargs):
    """파일을 생성하지 않는 subprocess.run fake입니다."""
    return MagicMock(returncode=1, stderr="no matching output found", stdout="")


# ──────────────────────────────────────────────────
# get_sbs_outputs
# ──────────────────────────────────────────────────

def test_get_sbs_outputs_returns_identifiers(tmp_path):
    sbs = tmp_path / "mat.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")
    outputs = get_sbs_outputs(sbs)
    assert "baseColor" in outputs
    assert "normal"    in outputs
    assert "roughness" in outputs


def test_get_sbs_outputs_empty_when_no_graphoutput(tmp_path):
    sbs = tmp_path / "empty.sbs"
    sbs.write_text(_SBS_NO_OUTPUTS, encoding="utf-8")
    assert get_sbs_outputs(sbs) == []


def test_get_sbs_outputs_empty_for_corrupt_xml(tmp_path):
    sbs = tmp_path / "corrupt.sbs"
    sbs.write_bytes(b"\x00\x01\x02 not xml at all \xFF")
    assert get_sbs_outputs(sbs) == []


def test_get_sbs_outputs_empty_for_missing_file(tmp_path):
    assert get_sbs_outputs(tmp_path / "nonexistent.sbs") == []


# ──────────────────────────────────────────────────
# render_thumbnail_with_fallback
# ──────────────────────────────────────────────────

def test_render_stage1_success(tmp_path):
    """1단계 기본 렌더링에서 바로 성공하면 (True, '') 반환."""
    sbs = tmp_path / "mat.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")
    out = tmp_path / "out"

    with patch("subprocess.run", side_effect=_fake_run_create_png("mat_bc.png")):
        ok, reason = render_thumbnail_with_fallback(sbs, out, "sbsrender.exe")

    assert ok is True
    assert reason == ""
    assert any(out.glob("*.png"))


def test_render_stage1_creates_output_dir(tmp_path):
    """output_dir이 존재하지 않아도 자동 생성되어야 합니다."""
    sbs = tmp_path / "mat.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")
    out = tmp_path / "deep" / "nested" / "out"

    with patch("subprocess.run", side_effect=_fake_run_create_png()):
        ok, _ = render_thumbnail_with_fallback(sbs, out, "sbsrender.exe")

    assert out.is_dir()
    assert ok is True


def test_render_stage2_success_with_xml_identifier(tmp_path):
    """1단계 실패 → 2단계에서 --input-graph-output 옵션으로 성공."""
    sbs = tmp_path / "mat.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")
    out = tmp_path / "out"
    call_count = 0

    def fake_run(cmd, **kwargs):
        nonlocal call_count
        call_count += 1
        # --input-graph-output 이 있을 때만 파일 생성 (2단계 이상)
        if "--input-graph-output" in cmd:
            out_dir = Path(cmd[cmd.index("--output-path") + 1])
            _write_fake_png(out_dir / "mat_baseColor.png")
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        ok, reason = render_thumbnail_with_fallback(sbs, out, "sbsrender.exe")

    assert ok is True
    assert reason == ""
    assert call_count >= 2   # 1단계 실패 + 2단계 최소 1회 성공


def test_render_all_fallbacks_fail_returns_false(tmp_path):
    """모든 폴백이 실패하면 (False, 비어있지 않은 원인 문자열) 반환."""
    sbs = tmp_path / "mat.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")

    with patch("subprocess.run", side_effect=_fake_run_no_output):
        ok, reason = render_thumbnail_with_fallback(sbs, tmp_path / "out", "sbsrender.exe")

    assert ok is False
    assert reason != ""


def test_render_all_fail_then_build_report(tmp_path):
    """모든 폴백 실패 후 analyze + generate_failure_report 파이프라인 동작 확인."""
    sbs = tmp_path / "no_output.sbs"
    sbs.write_text(_SBS_NO_OUTPUTS, encoding="utf-8")

    with patch("subprocess.run", side_effect=_fake_run_no_output):
        ok, reason = render_thumbnail_with_fallback(sbs, tmp_path / "out", "sbsrender.exe")

    assert ok is False

    result = analyze_failed_sbs(sbs, reason)
    assert result.failure_reason == FailureReason.NO_OUTPUT_NODE

    report = generate_failure_report([result])
    assert FailureReason.NO_OUTPUT_NODE in report
    assert report[FailureReason.NO_OUTPUT_NODE][0].path == str(sbs)


def test_render_timeout_returns_false_with_timeout_reason(tmp_path):
    """subprocess.TimeoutExpired 발생 시 (False, '...timeout...') 반환."""
    sbs = tmp_path / "slow.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")

    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("cmd", 30)):
        ok, reason = render_thumbnail_with_fallback(sbs, tmp_path / "out", "sbsrender.exe")

    assert ok is False
    assert "timeout" in reason


def test_render_stage4_uses_force_size_flag(tmp_path):
    """4단계에서 --set-value $outputsize 포함 명령으로만 성공하는 경우."""
    sbs = tmp_path / "legacy.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")

    def fake_run(cmd, **kwargs):
        # --set-value $outputsize... 가 있을 때만 파일 생성
        cmd_str = " ".join(cmd)
        if "--set-value" in cmd and "$outputsize" in cmd_str:
            out_dir = Path(cmd[cmd.index("--output-path") + 1])
            _write_fake_png(out_dir / "legacy_output.png")
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        ok, reason = render_thumbnail_with_fallback(sbs, tmp_path / "out", "sbsrender.exe")

    assert ok is True


def test_render_stage1_has_no_set_value(tmp_path):
    """1단계 명령에는 --set-value $outputsize가 포함되지 않아야 합니다."""
    sbs = tmp_path / "mat.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")
    first_cmd: list[str] = []

    def fake_run(cmd, **kwargs):
        if not first_cmd:
            first_cmd.extend(cmd)
        _write_fake_png(Path(cmd[cmd.index("--output-path") + 1]) / "out.png")
        return MagicMock(returncode=0, stderr="", stdout="")

    with patch("subprocess.run", side_effect=fake_run):
        render_thumbnail_with_fallback(sbs, tmp_path / "out", "sbsrender.exe")

    assert "--set-value" not in first_cmd


# ──────────────────────────────────────────────────
# analyze_failed_sbs
# ──────────────────────────────────────────────────

def test_analyze_xml_corrupt(tmp_path):
    """바이너리 손상 파일 → XML_CORRUPT."""
    sbs = tmp_path / "corrupt.sbs"
    sbs.write_bytes(b"\xFF\xFE binary garbage \x00\x01\x02")
    result = analyze_failed_sbs(sbs)
    assert result.failure_reason == FailureReason.XML_CORRUPT
    assert result.can_render is False


def test_analyze_no_output_node(tmp_path):
    """graphoutput이 없는 SBS → NO_OUTPUT_NODE."""
    sbs = tmp_path / "empty.sbs"
    sbs.write_text(_SBS_NO_OUTPUTS, encoding="utf-8")
    result = analyze_failed_sbs(sbs)
    assert result.failure_reason == FailureReason.NO_OUTPUT_NODE
    assert result.outputs_found == []


def test_analyze_timeout_detected_from_stderr(tmp_path):
    """stderr에 'timeout' 포함 → TIMEOUT (출력 노드 있어도 우선)."""
    sbs = tmp_path / "mat.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")
    result = analyze_failed_sbs(sbs, stderr="timeout")
    assert result.failure_reason == FailureReason.TIMEOUT
    assert len(result.outputs_found) == 3


def test_analyze_missing_dependency_detected(tmp_path):
    """XML에 기록된 의존성 파일이 실제로 없으면 MISSING_DEPENDENCY."""
    sbs = tmp_path / "dep.sbs"
    sbs.write_text(_SBS_WITH_DEP, encoding="utf-8")
    result = analyze_failed_sbs(sbs)
    assert result.failure_reason == FailureReason.MISSING_DEPENDENCY
    assert len(result.missing_deps) > 0


def test_analyze_missing_dependency_from_stderr_hint(tmp_path):
    """stderr에 'not found' 힌트가 있어도 MISSING_DEPENDENCY로 분류."""
    sbs = tmp_path / "mat.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")
    result = analyze_failed_sbs(sbs, stderr="Dependency not found: some_texture.png")
    assert result.failure_reason == FailureReason.MISSING_DEPENDENCY


def test_analyze_unknown_when_outputs_exist_no_clues(tmp_path):
    """출력 노드가 있고 의존성/타임아웃 단서가 없으면 UNKNOWN."""
    sbs = tmp_path / "mat.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")
    result = analyze_failed_sbs(sbs, stderr="some unexpected internal error")
    assert result.failure_reason == FailureReason.UNKNOWN
    assert len(result.outputs_found) == 3


def test_analyze_outputs_found_populated(tmp_path):
    """TIMEOUT/UNKNOWN 결과에도 outputs_found가 채워져야 합니다."""
    sbs = tmp_path / "mat.sbs"
    sbs.write_text(_SBS_WITH_OUTPUTS, encoding="utf-8")
    result = analyze_failed_sbs(sbs, stderr="timeout")
    assert set(result.outputs_found) == {"baseColor", "normal", "roughness"}


# ──────────────────────────────────────────────────
# generate_failure_report
# ──────────────────────────────────────────────────

def test_report_groups_by_reason():
    """여러 결과를 FailureReason별로 그룹핑합니다."""
    results = [
        SBSAnalysisResult(path="a.sbs", can_render=False, failure_reason=FailureReason.XML_CORRUPT),
        SBSAnalysisResult(path="b.sbs", can_render=False, failure_reason=FailureReason.NO_OUTPUT_NODE),
        SBSAnalysisResult(path="c.sbs", can_render=False, failure_reason=FailureReason.XML_CORRUPT),
        SBSAnalysisResult(path="d.sbs", can_render=False, failure_reason=FailureReason.TIMEOUT),
    ]
    report = generate_failure_report(results)
    assert len(report[FailureReason.XML_CORRUPT])     == 2
    assert len(report[FailureReason.NO_OUTPUT_NODE])  == 1
    assert len(report[FailureReason.TIMEOUT])         == 1
    assert FailureReason.MISSING_DEPENDENCY not in report   # 빈 카테고리 제외


def test_report_empty_input_returns_empty_dict():
    assert generate_failure_report([]) == {}


def test_report_none_failure_reason_mapped_to_unknown():
    """failure_reason=None 인 결과는 UNKNOWN으로 그룹핑되어야 합니다."""
    results = [
        SBSAnalysisResult(path="x.sbs", can_render=False, failure_reason=None),
    ]
    report = generate_failure_report(results)
    assert FailureReason.UNKNOWN in report
    assert len(report[FailureReason.UNKNOWN]) == 1


def test_report_path_preserved():
    """리포트의 각 항목이 원본 SBSAnalysisResult를 그대로 담아야 합니다."""
    r = SBSAnalysisResult(
        path="my_mat.sbs",
        can_render=False,
        failure_reason=FailureReason.TIMEOUT,
        outputs_found=["baseColor"],
    )
    report = generate_failure_report([r])
    assert report[FailureReason.TIMEOUT][0] is r
