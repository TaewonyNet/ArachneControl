"""인메모리 로그 링버퍼 — WebUI 로그 확인용(파일·외부 의존 없음).

`arachne` 로거에 핸들러로 붙여 최근 N개 레코드를 보관한다. GET /admin/logs 가 읽는다.
"""
from __future__ import annotations

import logging
from collections import deque
from datetime import datetime
from typing import Any


class RingBufferHandler(logging.Handler):
    """최근 N개 로그 레코드를 메모리에 유지하는 핸들러."""

    def __init__(self, capacity: int = 500) -> None:
        super().__init__()
        self.buffer: deque[dict[str, Any]] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.buffer.append({
                "time": datetime.fromtimestamp(record.created).isoformat(timespec="seconds"),
                "level": record.levelname,
                "name": record.name,
                "message": record.getMessage(),
            })
        except Exception:
            # 로깅 핸들러는 절대 예외를 전파하지 않는다.
            pass

    def records(self, limit: int = 100) -> list[dict[str, Any]]:
        """최근 limit개(시간순) 반환."""
        items = list(self.buffer)
        if limit > 0:
            items = items[-limit:]
        return items


# 앱 전역 단일 버퍼(main.py가 arachne 로거에 부착).
LOG_BUFFER = RingBufferHandler()
