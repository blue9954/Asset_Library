"""
core/cancellation.py — 오래 걸리는 파일 탐색을 중간에 멈추기 위한 협조적 취소

작업 스레드에서 cancellable() 로 감싸 실행하면, 그 안에서 호출되는
check_cancelled() 가 취소 요청 시 OperationCancelled 를 발생시킵니다.
감싸지 않은 곳(CLI, 테스트 등)에서는 아무 일도 하지 않습니다.

파일 하나의 처리가 중간에 끊기지 않도록 check_cancelled() 는 파일과 파일 사이에서 호출하세요.
"""
from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

_local = threading.local()   # 다른 스레드의 작업에 영향을 주지 않음


class OperationCancelled(Exception):
    """사용자가 작업을 취소함."""


@contextmanager
def cancellable(is_cancelled: Callable[[], bool]) -> Iterator[None]:
    """블록 안에서 check_cancelled() 가 is_cancelled 를 확인하도록 합니다."""
    previous = getattr(_local, "is_cancelled", None)
    _local.is_cancelled = is_cancelled
    try:
        yield
    finally:
        _local.is_cancelled = previous


def check_cancelled() -> None:
    is_cancelled = getattr(_local, "is_cancelled", None)
    if is_cancelled is not None and is_cancelled():
        raise OperationCancelled
