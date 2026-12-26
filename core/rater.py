"""
core/rater.py — 썸네일 별점(Star Rating) 읽기/쓰기

저장 위치: thumbnail/{파일명.확장자}.stars  (정수 1–5, 파일 없으면 0)
"""
from __future__ import annotations

from pathlib import Path

from .sidecar import stars_path_for
from .writable import make_writable, remove_file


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
        remove_file(sp)
        return
    sp.parent.mkdir(parents=True, exist_ok=True)
    make_writable(sp)
    sp.write_text(str(min(5, stars)), encoding="utf-8")
