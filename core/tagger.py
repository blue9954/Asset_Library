"""
core/tagger.py — PascalCase 파일명 → 해시태그 추출 및 .tags 파일 관리

파일 형식 (.tags):
  각 줄에 해시태그 하나 (#Cliff, #Jungle ...)
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

from . import sidecar
from .cancellation import check_cancelled
from .scanner import SBSFileInfo


def split_pascal_case(name: str) -> list[str]:
    """
    PascalCase / snake_case / 혼합 문자열을 단어 단위로 분리합니다.

    예:
      "DeteCliffJungle"  → ["Dete", "Cliff", "Jungle"]
      "rock_surface_wet" → ["Rock", "Surface", "Wet"]
      "Cliff"            → ["Cliff"]
      "DeteLava_v2"      → ["Dete", "Lava", "V2"]
    """
    words: list[str] = []
    for part in name.split("_"):
        if not part:
            continue
        pascal_words = re.findall(r"[A-Z][a-z0-9]*", part)
        if pascal_words:
            words.extend(pascal_words)
        else:
            # 소문자만 있는 단어 → 첫 글자 대문자로 정규화
            words.append(part.capitalize())
    return words


def extract_tags(stem: str) -> list[str]:
    """파일명 stem 에서 #태그 목록을 추출합니다."""
    return [f"#{w}" for w in split_pascal_case(stem)]


def tags_path_for(info: SBSFileInfo) -> Path:
    """SBSFileInfo 에 대응하는 .tags 파일 경로를 반환합니다 (thumbnail/ 서브폴더)."""
    return sidecar.tags_path_for(info.sbs_path)


def save_tags(path: Path, tags: list[str]) -> None:
    """태그 목록을 파일에 저장합니다 (한 줄에 하나)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(tags), encoding="utf-8")


def load_tags(path: Path) -> list[str]:
    """태그 파일을 읽어 목록으로 반환합니다. 없으면 빈 리스트."""
    if not path.exists():
        return []
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def ensure_tags(info: SBSFileInfo) -> list[str]:
    """
    .tags 파일이 없으면 파일명에서 추출하여 저장하고 반환합니다.
    이미 있으면 그대로 로드합니다.
    """
    path = tags_path_for(info)
    if not path.exists():
        tags = extract_tags(info.stem)
        path.parent.mkdir(parents=True, exist_ok=True)
        save_tags(path, tags)
    return load_tags(path)


def load_tag_map(infos: list[SBSFileInfo], progress_callback=None) -> dict[Path, list[str]]:
    """
    모든 파일의 태그를 읽어 {원본 경로: 태그 목록}으로 반환합니다.

    .tags 파일이 없으면 파일명에서 계산만 하고 저장하지 않습니다.
    (수만 개 폴더에서 파일을 하나씩 만들면 몇 분이 걸리고, 내용은 언제든 다시 계산할 수 있음)
    파일마다 디스크를 조회하므로 백그라운드 스레드에서 호출하세요.
    progress_callback(처리 수, 전체 수) 은 파일마다 호출됩니다.
    """
    tag_map: dict[Path, list[str]] = {}
    for count, info in enumerate(infos, 1):
        check_cancelled()
        try:
            path = tags_path_for(info)
            tags = load_tags(path) if path.exists() else extract_tags(info.stem)
        except (OSError, UnicodeDecodeError):   # 손상·접근 불가 — 파일명 태그로 대체
            tags = extract_tags(info.stem)
        tag_map[info.sbs_path] = tags
        if progress_callback:
            progress_callback(count, len(infos))
    return tag_map


def _tags_of(info: SBSFileInfo, tag_map: dict[Path, list[str]] | None) -> list[str]:
    tags = tag_map.get(info.sbs_path) if tag_map is not None else None
    return ensure_tags(info) if tags is None else tags


# 아래 함수들은 tag_map(load_tag_map 결과)을 주면 디스크를 읽지 않습니다.

def collect_tag_counts(infos: list[SBSFileInfo], tag_map=None) -> Counter[str]:
    """모든 파일의 태그 빈도를 집계합니다."""
    counter: Counter[str] = Counter()
    for info in infos:
        counter.update(_tags_of(info, tag_map))
    return counter


def files_for_tag(tag: str, infos: list[SBSFileInfo], tag_map=None) -> list[SBSFileInfo]:
    """특정 태그가 있는 파일 목록을 반환합니다."""
    return files_for_tags(frozenset({tag}), infos, tag_map)


def files_for_tags(tags: frozenset, infos: list[SBSFileInfo], tag_map=None) -> list[SBSFileInfo]:
    """tags 집합의 모든 태그를 포함한 파일만 반환합니다 (AND 조건)."""
    if not tags:
        return list(infos)
    return [info for info in infos if tags.issubset(_tags_of(info, tag_map))]
