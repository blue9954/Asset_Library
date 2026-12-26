"""
core/hasher.py — SHA-256 해시 생성 및 변경 감지

해시 파일 형식 (한 줄):
  <hex_hash>  <filename>  <iso_timestamp>

예:
  a3f9d2e1b8c4...  Forest_Floor.sbs  2026-04-17T14:23:11
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

from .cancellation import check_cancelled
from .scanner import SBSFileInfo
from .writable import make_writable, remove_file

_CHUNK = 65536   # 64 KB 청크로 읽기


# ──────────────────────────────────────────────────
# 해시 계산
# ──────────────────────────────────────────────────
def compute_hash(path: Path) -> str:
    """파일의 SHA-256 hex digest 를 반환합니다."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            check_cancelled()
            h.update(chunk)
    return h.hexdigest()


# ──────────────────────────────────────────────────
# 해시 파일 I/O
# ──────────────────────────────────────────────────
def _write_hash_file(hash_path: Path, hex_digest: str, sbs_path: Path) -> None:
    hash_path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().isoformat(timespec="seconds")
    make_writable(hash_path)
    hash_path.write_text(
        f"{hex_digest}  {sbs_path.name}  {timestamp}\n",
        encoding="utf-8",
    )


def _read_hash_file(hash_path: Path) -> str | None:
    """저장된 hex digest 를 반환합니다. 파일이 없거나 손상되면 None."""
    if not hash_path.exists():
        return None
    try:
        line = hash_path.read_text(encoding="utf-8").strip()
        return line.split()[0] if line else None
    except (OSError, IndexError):
        return None


# ──────────────────────────────────────────────────
# 공개 API
# ──────────────────────────────────────────────────
def check_changed(info: SBSFileInfo) -> bool:
    """
    SBS/SPP 파일의 현재 해시와 저장된 해시를 비교합니다.

    mtime 빠른 경로: 해시 파일이 소스 파일보다 새것이면 SHA-256 계산을 생략합니다.
    대형 SPP 파일(수백 MB)에서 스캔 속도를 크게 향상시킵니다.

    Returns
    -------
    bool
        True = 변경됨 (또는 해시 파일 없음 = 신규)
        False = 변경 없음
    """
    stored = _read_hash_file(info.hash_path)
    if stored is None:
        return True                   # 해시 파일 없음 → 신규

    # mtime 빠른 경로: 해시 파일이 소스보다 명확히 더 새것이면 미변경으로 판단
    # (>= 대신 > 사용: 같은 타임스탬프이면 보수적으로 SHA-256 계산)
    try:
        if info.hash_path.stat().st_mtime > info.sbs_path.stat().st_mtime:
            return False
    except OSError:
        pass

    current = compute_hash(info.sbs_path)
    return current != stored


def save_hash(info: SBSFileInfo) -> str:
    """
    현재 해시를 계산하고 .sha256 파일에 저장합니다.

    Returns
    -------
    str
        계산된 hex digest
    """
    digest = compute_hash(info.sbs_path)
    _write_hash_file(info.hash_path, digest, info.sbs_path)
    return digest


def delete_hash(info: SBSFileInfo) -> None:
    """해시 파일을 삭제합니다 (다음 실행 시 재렌더링 강제)."""
    remove_file(info.hash_path)


def delete_hashes_in_folder(folder: Path) -> int:
    """
    folder 하위의 모든 .sha256 파일을 삭제하고 삭제 건수를 반환합니다.

    MainWindow._reset_hashes_in 에서 호출하며,
    단독으로 테스트하기 위해 순수 함수로 분리했습니다.
    """
    count = 0
    for h in folder.rglob("*.sha256"):
        remove_file(h)
        count += 1
    return count


def delete_sp_previews_in_folder(folder: Path) -> int:
    """
    folder 하위의 모든 *_preview.png 파일을 삭제하고 삭제 건수를 반환합니다.

    SP 모드에서 해시 초기화 시 뷰포트 스크린샷 썸네일도 함께 삭제하기 위해 사용합니다.
    삭제 후 재스캔하면 has_thumbnail=False 가 되어 썸네일 재생성이 가능합니다.
    """
    count = 0
    for p in folder.rglob("*_preview.png"):
        remove_file(p)
        count += 1
    return count


def update_changed_flags(infos: list[SBSFileInfo]) -> list[SBSFileInfo]:
    """
    SBSFileInfo 목록의 hash_changed 필드를 일괄 갱신하여 반환합니다.
    원본 리스트를 수정하지 않고 새 리스트를 반환합니다.
    """
    updated = []
    for info in infos:
        check_cancelled()
        from dataclasses import replace
        updated.append(replace(info, hash_changed=check_changed(info)))
    return updated
