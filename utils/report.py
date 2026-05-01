"""
utils/report.py — 실패 TXT + 전체 JSON 리포트 저장
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from core.batch_runner import BatchSummary, FileStatus


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def save_failed_txt(summary: BatchSummary, workspace: Path) -> Path | None:
    """
    실패 목록 TXT 파일을 작업 폴더에 저장합니다.
    실패 항목이 없으면 None 을 반환합니다.
    """
    failed_results = [
        r for r in summary.results
        if r.status not in (FileStatus.SUCCESS, FileStatus.SKIPPED)
    ]
    if not failed_results:
        return None

    ts   = _timestamp()
    path = workspace / f"failed_{ts}.txt"

    lines = [
        "SDS Library Tool — 실패 목록",
        f"생성일시: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"작업 폴더: {workspace}",
        "─" * 50,
    ]
    for r in failed_results:
        lines.append(f"[{r.tag}]  {r.info.sbs_path.parent.name}/{r.info.sbs_path.name}")
        if r.error_msg:
            lines.append(f"  → {r.error_msg}")
    lines += [
        "─" * 50,
        f"총 처리: {summary.total}개",
        f"성공:    {summary.success}개",
        f"실패:    {summary.failed}개",
        f"불량:    {summary.blank_removed}개",
        f"건너뜀:  {summary.skipped}개",
    ]

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def save_report_json(summary: BatchSummary, workspace: Path) -> Path:
    """전체 리포트 JSON 파일을 작업 폴더에 저장합니다."""
    ts   = _timestamp()
    path = workspace / f"report_{ts}.json"

    data = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "workspace": str(workspace),
        "summary": {
            "total":         summary.total,
            "success":       summary.success,
            "failed":        summary.failed,
            "blank_removed": summary.blank_removed,
            "skipped":       summary.skipped,
            "elapsed_seconds": round(summary.elapsed_seconds, 1),
        },
        "files": [
            {
                "path":        str(r.info.sbs_path),
                "status":      r.tag,
                "sbsar":       str(r.sbsar_path) if r.sbsar_path else None,
                "thumbnail":   str(r.thumbnail_path) if r.thumbnail_path else None,
                "elapsed_ms":  r.elapsed_ms,
                "error":       r.error_msg or None,
            }
            for r in summary.results
        ],
    }

    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path
