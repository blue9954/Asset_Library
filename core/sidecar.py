"""
core/sidecar.py — 원본 파일 옆 thumbnail/ 폴더에 저장하는 부속 파일의 이름 규칙

  <파일명.확장자>_preview.png   썸네일
  <파일명.확장자>.sha256        변경 감지 해시
  <파일명.확장자>.stars         별점
  <파일명.확장자>.tags          태그

확장자를 포함하므로 같은 폴더의 a.psd 와 a.jpg 가 서로 덮어쓰지 않습니다.
이전 버전은 확장자 없는 이름(a_preview.png 등)을 공유했으며,
migrate_legacy_sidecars() 가 스캔 시 새 이름으로 옮깁니다.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from .writable import remove_file

THUMB_SUBDIR = "thumbnail"

# 부속 파일을 가질 수 있는 원본 형식 (이전 이름을 공유하던 파일을 찾는 데 사용)
ASSET_EXTENSIONS = (
    ".sbs", ".spp", ".blend", ".psd", ".jpg", ".jpeg", ".fbx",
    ".hip", ".hipnc", ".hiplc",
)

_PREVIEW = "_preview.png"
_HASH    = ".sha256"
_STARS   = ".stars"
_TAGS    = ".tags"


def _sidecar(source_path: Path, suffix: str) -> Path:
    return source_path.parent / THUMB_SUBDIR / f"{source_path.name}{suffix}"


def preview_path_for(source_path: Path) -> Path:
    """썸네일 저장 경로 (존재 여부 무관)."""
    return _sidecar(source_path, _PREVIEW)


def hash_path_for(source_path: Path) -> Path:
    return _sidecar(source_path, _HASH)


def stars_path_for(source_path: Path) -> Path:
    return _sidecar(source_path, _STARS)


def tags_path_for(source_path: Path) -> Path:
    return _sidecar(source_path, _TAGS)


# ──────────────────────────────────────────────────
# 이전 이름 → 새 이름
# ──────────────────────────────────────────────────
def migrate_legacy_sidecars(source_path: Path) -> None:
    """
    확장자 없는 이전 부속 파일을 새 이름으로 옮깁니다. 이미 있는 새 파일은 덮어쓰지 않습니다.

    같은 이름의 원본이 여럿이면(a.psd, a.jpg) 한 번에 함께 처리합니다.
      - 별점·태그: 함께 쓰던 값이므로 모든 원본에 복사
      - 썸네일·해시: 해시 파일에 기록된 파일명이 마지막으로 처리한 원본이므로 그 원본에만 이동.
        기록이 없으면 썸네일을 모두에 복사하고, 해시가 없으므로 다음 생성 때 갱신됨
    """
    folder    = source_path.parent
    stem      = source_path.stem
    thumb_dir = folder / THUMB_SUBDIR

    # "a.psd.jpg" 의 이전 이름은 "a.psd" 의 새 이름과 같으므로 건드리지 않음
    if Path(stem).suffix.lower() in ASSET_EXTENSIONS and (folder / stem).exists():
        return

    try:
        _collect_oldest_layout(source_path)
        legacy = {s: thumb_dir / f"{stem}{s}" for s in (_PREVIEW, _HASH, _STARS, _TAGS)}
        if not any(p.exists() for p in legacy.values()):
            return

        siblings = [source_path] + [
            p for ext in ASSET_EXTENSIONS
            if ext != source_path.suffix.lower() and (p := folder / f"{stem}{ext}").is_file()
        ]
        for suffix in (_STARS, _TAGS):
            _distribute(legacy[suffix], siblings, suffix)

        owner = _hash_owner(legacy[_HASH], siblings)
        if owner:
            _distribute(legacy[_PREVIEW], [owner], _PREVIEW)
            _distribute(legacy[_HASH], [owner], _HASH)
            return

        # SPP 는 전용 이름을 쓰고 있었으므로, 공유하던 파일은 다른 원본의 것으로 봄
        shared_with_sbsar = (folder / f"{stem}.sbsar").exists()
        candidates = [p for p in siblings if p.suffix.lower() != ".spp"]
        if not candidates and not shared_with_sbsar:
            candidates = siblings
        if candidates:
            _distribute(legacy[_PREVIEW], candidates, _PREVIEW)
            # 어느 원본의 해시인지 알 수 없으면 "변경 없음" 오판을 막기 위해 버림
            remove_file(legacy[_HASH])
    except OSError:
        pass   # 읽기 전용 폴더 등 — 이전 파일은 그대로 남아 다음 스캔에서 재시도


def _collect_oldest_layout(source_path: Path) -> None:
    """원본 바로 옆에 저장하던 가장 오래된 배치를 thumbnail/ 안의 이전 이름으로 모읍니다."""
    thumb_dir = source_path.parent / THUMB_SUBDIR
    for suffix in (_PREVIEW, _HASH, _TAGS):
        old = source_path.parent / f"{source_path.stem}{suffix}"
        new = thumb_dir / old.name
        if old.exists() and not new.exists() and not _sidecar(source_path, suffix).exists():
            thumb_dir.mkdir(exist_ok=True)
            old.rename(new)


def _hash_owner(legacy_hash: Path, siblings: list[Path]) -> Path | None:
    """해시 파일("<hash>  <파일명>  <시각>")에 기록된 원본. 알 수 없으면 None."""
    try:
        parts = legacy_hash.read_text(encoding="utf-8").strip().split("  ")
    except (OSError, UnicodeDecodeError):
        return None
    name = "  ".join(parts[1:-1]).casefold()
    return next((p for p in siblings if p.name.casefold() == name), None)


def _distribute(legacy: Path, sources: list[Path], suffix: str) -> None:
    """legacy 를 각 원본의 새 이름으로 복사하고, 모두 성공한 뒤에만 삭제합니다."""
    if not legacy.exists():
        return
    for source in sources:
        target = _sidecar(source, suffix)
        if not target.exists():
            shutil.copy2(legacy, target)   # 해시의 수정 시각 비교를 위해 시각 유지
    remove_file(legacy)
