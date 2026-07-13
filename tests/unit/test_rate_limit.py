# -*- coding: utf-8 -*-
"""GT-ratelimit: rate-limit 미들웨어(specs/08 §7) — 고정 윈도 상한·429·op 키 우선."""
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from arachne.adapters.rate_limit import RateLimitMiddleware


def _build_app(limit_per_minute: int, on_limited=None) -> Starlette:
    async def ok(request):
        return PlainTextResponse("ok")

    app = Starlette(routes=[Route("/x", ok), Route("/health", ok)])
    app.add_middleware(RateLimitMiddleware, limit_per_minute=limit_per_minute, on_limited=on_limited)
    return app


def test_rate_limit_blocks_after_threshold_GT_ratelimit():
    """GT-ratelimit: 상한(3) 이내는 200, 초과 요청은 429 + Retry-After."""
    hits = {"n": 0}
    app = _build_app(3, on_limited=lambda: hits.__setitem__("n", hits["n"] + 1))
    client = TestClient(app)
    for _ in range(3):
        r = client.get("/x")
        assert r.status_code == 200, f"상한 내 요청이 거부됨: {r.status_code}"
    r4 = client.get("/x")
    assert r4.status_code == 429, f"상한 초과인데 거부 안 됨: {r4.status_code}"
    assert "Retry-After" in r4.headers, "Retry-After 헤더 누락"
    assert hits["n"] == 1, f"on_limited 콜백 미호출 또는 중복 호출: {hits['n']}"


def test_rate_limit_disabled_when_zero_GT_ratelimit():
    """GT-ratelimit: limit_per_minute<=0이면 비활성(무제한 통과)."""
    app = _build_app(0)
    client = TestClient(app)
    for _ in range(10):
        r = client.get("/x")
        assert r.status_code == 200, f"비활성 모드인데 차단됨: {r.status_code}"


def test_rate_limit_exempts_health_GT_ratelimit():
    """GT-ratelimit: /health는 exempt_paths 기본값이라 상한 소진과 무관하게 항상 통과."""
    app = _build_app(1)
    client = TestClient(app)
    assert client.get("/x").status_code == 200
    assert client.get("/x").status_code == 429, "상한(1) 초과 후에도 /x가 통과됨"
    for _ in range(5):
        assert client.get("/health").status_code == 200, "/health가 rate-limit에 걸림(면제 대상)"


def test_rate_limit_op_key_isolated_from_ip_GT_ratelimit():
    """GT-ratelimit: 같은 클라이언트(IP)라도 op 쿼리파라미터가 다르면 별도 버킷(op 키 우선,
    터널 뒤 IP 수렴 문제 대비)."""
    app = _build_app(1)
    client = TestClient(app)
    assert client.get("/x?op=op_a").status_code == 200
    assert client.get("/x?op=op_a").status_code == 429, "같은 op가 상한 초과인데 통과됨"
    assert client.get("/x?op=op_b").status_code == 200, "다른 op인데 같은 버킷을 공유함"
