"""
core/favorites.py — 즐겨찾기 파일 목록 관리

저장 위치: ~/.sd_library/favorites.json
워크스페이스 무관, 애플리케이션 전역 저장.
"""
from __future__ import annotations

import json
from pathlib import Path

_FAVORITES_FILE = Path.home() / ".sd_library" / "favorites.json"


def _load() -> set[str]:
    if not _FAVORITES_FILE.exists():
        return set()
    try:
        data = json.loads(_FAVORITES_FILE.read_text(encoding="utf-8"))
        return set(data.get("favorites", []))
    except Exception:
        return set()


def _save(paths: set[str]) -> None:
    _FAVORITES_FILE.parent.mkdir(parents=True, exist_ok=True)
    _FAVORITES_FILE.write_text(
        json.dumps({"favorites": sorted(paths)}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def load_favorites() -> set[str]:
    """즐겨찾기 파일 경로 집합 반환 (문자열)."""
    return _load()


def is_favorite(path: Path) -> bool:
    return str(path) in _load()


def add_favorite(path: Path) -> None:
    paths = _load()
    paths.add(str(path))
    _save(paths)


def remove_favorite(path: Path) -> None:
    paths = _load()
    paths.discard(str(path))
    _save(paths)


def toggle_favorite(path: Path) -> bool:
    """즐겨찾기 토글. 추가되면 True, 제거되면 False 반환."""
    paths = _load()
    key = str(path)
    if key in paths:
        paths.discard(key)
        _save(paths)
        return False
    paths.add(key)
    _save(paths)
    return True
