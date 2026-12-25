"""
core/rater.py — 썸네일 별점(Star Rating) 읽기/쓰기

저장 위치: thumbnail/{stem}.stars  (정수 1–5, 파일 없으면 0)
"""
from __future__ import annotations

from pathlib import Path

from .scanner import _thumb_dir


def stars_path_for(path: Path) -> Path:
    """path 에 대응하는 .stars 파일 경로 (thumbnail/ 서브폴더)."""
    return _thumb_dir(path) / f"{path.stem}.stars"


def get_rating(path: Path) -> int:
    """별점 반환. 0 = 미설정."""
    sp = stars_path_for(path)
    if not sp.exists():
        return 0
    try:
        return max(0, min(5, int(sp.read_text(encoding="utf-8").strip())))
    except (ValueError, OSError):
        return 0


def set_rating(path: Path, stars: int) -> None:
    """별점 저장. stars=0 이면 파일 삭제."""
    sp = stars_path_for(path)
    if stars <= 0:
        sp.unlink(missing_ok=True)
        return
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(str(min(5, stars)), encoding="utf-8")
