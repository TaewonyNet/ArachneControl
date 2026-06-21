"""GT-cors: CORS 보안 — credentials=False(D-cors). Phase 3 기본 보안 점검.

credentials=True + origins=["*"]는 브라우저가 거부 → 우리는 토큰 인증(쿠키 미사용)이므로
allow_credentials=False. 응답에 Access-Control-Allow-Credentials: true 가 없어야 한다.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from arachne.main import app


def test_cors_no_credentials_GT_cors() -> None:
    """GT-cors: cross-origin 응답에 ACAO 부여되되 Allow-Credentials:true 부재."""
    client = TestClient(app)  # 헤더 검사만 — lifespan 불요
    resp = client.get("/health", headers={"Origin": "https://example.com"})
    assert resp.status_code == 200
    headers_lower = {k.lower() for k in resp.headers.keys()}
    # CORS 미들웨어가 허용 origin에 ACAO 부여
    assert "access-control-allow-origin" in headers_lower, "CORS ACAO 미설정"
    # D-cors: credentials=False → Allow-Credentials: true 가 있으면 위반
    assert resp.headers.get("access-control-allow-credentials") != "true", \
        "credentials=True + '*' 조합(브라우저 거부) — D-cors 위반"
