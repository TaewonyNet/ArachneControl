# -*- coding: utf-8 -*-
"""공개 엔드포인트 rate-limit 미들웨어 (specs/08 §7).

고정 윈도(60s) · 인메모리 카운터. 단일 프로세스·단일 이벤트루프 전제(00_ARCHITECTURE NFR)라
락 없이도 dict 갱신이 원자적(체크-후-증가 사이 await 없음)이다.

버킷(둘 이상이면 하나라도 넘으면 429):
- `?op=` 없음: 그 IP 버킷, 상한 = limit.
- `?op=` 있음: op 버킷(상한 = limit, op 는 인가 단위·96bit) + 그 IP 의 op 트래픽 버킷(상한 = limit ×
  ip_multiplier). 뒤엣것이 `?op=` 를 요청마다 바꿔 새 버킷을 받는 우회를 막는다(전에는 op 버킷만 봐서
  무한 우회가 됐다). 한 사람이 탭 여러 개(op 여러 개)를 쓰는 건 배수로 허용.
- 실제 IP: cloudflared 터널·로컬 리버스 프록시 뒤에서는 모든 요청이 루프백에서 오므로, **루프백에서 온
  요청에 한해서만** `CF-Connecting-IP` / `X-Forwarded-For` 첫 값을 믿는다(외부가 보낸 헤더는 무시).
"""
from __future__ import annotations

import time
import ipaddress
from collections.abc import Mapping
from typing import Awaitable, Callable

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

_WINDOW_SECS = 60.0
# 정리 임계치: 서로 다른 키(op/IP)가 이 수를 넘으면 만료분을 청소한다(무제한 메모리 성장 방지).
_SWEEP_THRESHOLD = 5000


_PROXY_HEADERS = ("cf-connecting-ip", "x-forwarded-for")


def _valid_ip(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def client_ip(peer: str | None, headers: Mapping[str, str]) -> str:
    """요청의 실제 클라이언트 IP. 프록시 헤더는 peer 가 루프백(로컬 터널·프록시)일 때만 쓴다."""
    if peer is None:
        return "unknown"
    peer_ip = _valid_ip(peer)
    if peer_ip is not None and ipaddress.ip_address(peer_ip).is_loopback:
        for name in _PROXY_HEADERS:
            raw = headers.get(name)
            if raw:
                forwarded = _valid_ip(raw.split(",")[0])
                if forwarded:
                    return forwarded
    return peer


class RateLimitMiddleware(BaseHTTPMiddleware):
    """분당 요청 상한(고정 윈도). `limit_per_minute <= 0`이면 통과(비활성)."""

    def __init__(
        self,
        app,
        *,
        limit_per_minute: int,
        exempt_paths: frozenset[str] = frozenset({"/health"}),
        on_limited: Callable[[], None] | None = None,
        ip_multiplier: int = 5,
    ) -> None:
        super().__init__(app)
        self._limit = limit_per_minute
        self._ip_limit = limit_per_minute * max(1, ip_multiplier)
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

        now = time.monotonic()
        self._sweep_expired(now)
        peer = request.client.host if request.client else None
        ip = client_ip(peer, request.headers)
        op = request.query_params.get("op")
        if op:
            # op 버킷 + 그 IP 의 op 트래픽 전체(배수 상한) — 무작위 op 우회 차단
            buckets = [(f"op:{op}", self._limit), (f"ipop:{ip}", self._ip_limit)]
        else:
            buckets = [(f"ip:{ip}", self._limit)]
        over: float | None = None  # 넘은 버킷의 윈도 시작 시각
        for key, limit in buckets:
            start, count = self._window.get(key, (now, 0))
            if now - start >= _WINDOW_SECS:
                start, count = now, 0
            count += 1
            self._window[key] = (start, count)
            if count > limit and over is None:
                over = start

        if over is not None:
            if self._on_limited is not None:
                self._on_limited()
            retry_after = max(1, int(_WINDOW_SECS - (now - over)))
            return JSONResponse(
                {"detail": "요청 한도 초과(rate limit). 잠시 후 재시도하세요."},
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
        return await call_next(request)
