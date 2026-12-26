"""
core/writable.py — 읽기 전용 파일을 쓰거나 지우기 직전에 처리

폴더 전체를 미리 바꾸지 않고 실제로 쓸 파일만 해제합니다.
(대량 폴더나 네트워크 드라이브에서는 일괄 해제가 몇 분씩 걸림)
"""
from __future__ import annotations

import os
import stat
from pathlib import Path


def make_writable(*paths: Path) -> None:
    """존재하는 파일의 읽기 전용을 해제합니다. 실패하면 이어지는 쓰기에서 오류가 드러납니다."""
    for path in paths:
        try:
            mode = path.stat().st_mode
            if not mode & stat.S_IWRITE:
                path.chmod(mode | stat.S_IWRITE)
        except OSError:
            pass


def remove_file(path: Path) -> None:
    """읽기 전용이어도 파일을 삭제합니다. 없으면 무시합니다."""
    make_writable(path)
    path.unlink(missing_ok=True)


def retry_writable(function, path, _exc) -> None:
    """shutil.rmtree(onexc=...) 용 — 읽기 전용을 해제하고 한 번 더 시도합니다."""
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    function(path)
