# -*- coding: utf-8 -*-
"""공개 엔드포인트 rate-limit 미들웨어 (specs/08 §7).

고정 윈도(60s) · 인메모리 카운터. 단일 프로세스·단일 이벤트루프 전제(00_ARCHITECTURE NFR)라
락 없이도 dict 갱신이 원자적(체크-후-증가 사이 await 없음)이다.

키 우선순위: `op` 쿼리 파라미터(있으면) > client IP. cloudflared quick tunnel 등 리버스
프록시 뒤에서는 모든 외부 요청의 `request.client.host`가 로컬 루프백으로 수렴해 IP 기반
쓰로틀이 무력화될 수 있으므로, 이 시스템의 실제 인가 단위인 op_id(96bit 엔트로피,
`secrets.token_hex(12)`)를 우선한다(specs/08 §7 "op 비밀성" 모델과 일관).
"""
from __future__ import annotations

import time
from typing import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

_WINDOW_SECS = 60.0
# 정리 임계치: 서로 다른 키(op/IP)가 이 수를 넘으면 만료분을 청소한다(무제한 메모리 성장 방지).
_SWEEP_THRESHOLD = 5000


def _rate_limit_key(request: Request) -> str:
    op = request.query_params.get("op")
    if op:
        return f"op:{op}"
    client = request.client
    ip = client.host if client else "unknown"
    return f"ip:{ip}"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """분당 요청 상한(고정 윈도). `limit_per_minute <= 0`이면 통과(비활성)."""

    def __init__(
        self,
        app,
        *,
        limit_per_minute: int,
        exempt_paths: frozenset[str] = frozenset({"/health"}),
        on_limited: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(app)
        self._limit = limit_per_minute
        self._exempt = exempt_paths
        self._on_limited = on_limited
        self._window: dict[str, tuple[float, int]] = {}

    def _sweep_expired(self, now: float) -> None:
        if len(self._window) < _SWEEP_THRESHOLD:
            return
        expired = [k for k, (start, _) in self._window.items() if now - start >= _WINDOW_SECS]
        for k in expired:
            del self._window[k]

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if self._limit <= 0 or request.url.path in self._exempt:
            return await call_next(request)

        key = _rate_limit_key(request)
        now = time.monotonic()
        self._sweep_expired(now)
        start, count = self._window.get(key, (now, 0))
        if now - start >= _WINDOW_SECS:
            start, count = now, 0
        count += 1
        self._window[key] = (start, count)

        if count > self._limit:
            if self._on_limited is not None:
                self._on_limited()
            retry_after = max(1, int(_WINDOW_SECS - (now - start)))
            return JSONResponse(
                {"detail": "요청 한도 초과(rate limit). 잠시 후 재시도하세요."},
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
        return await call_next(request)
