"""GT-mcp-server: `/mcp`(MCP 서버 마운트)도 관리 토큰으로 보호된다.

회귀: `/mcp`는 `require_admin` 라우터 밖에 마운트돼 ENABLE_MCP=1이면 토큰 없이
connect/action/run_recipe를 부를 수 있었다(터널·PUBLIC_URL로 노출 시 원격 제어 가능).
MCP 클라이언트는 헤더를 붙이므로 `Authorization: Bearer`/`X-Admin-Token`만 받는다.
"""
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from arachne.config import settings

pytest.importorskip("mcp", reason="arachne[mcp] extra(mcp SDK) 미설치 — 스킵")

_TOKEN = "mcp-auth-test-token"
# streamable-http initialize 요청(인증 통과 후 MCP 계층까지 도달하는지 확인용).
_INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "auth-test", "version": "0"},
    },
}
_ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def client(tmp_path) -> Iterator[TestClient]:
    saved = (settings.DB_URL, settings.ADMIN_TOKEN, settings.DISABLE_AUTH, settings.ENABLE_MCP)
    settings.DB_URL = f"sqlite:///{tmp_path / 'mcp_auth.db'}"
    settings.ADMIN_TOKEN = _TOKEN
    settings.DISABLE_AUTH = False
    settings.ENABLE_MCP = True
    from arachne.main import app

    # MCP SDK의 DNS-rebinding 보호가 Host=localhost류만 허용 — 실제 접속과 같은 Host로 부른다.
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        yield c
    settings.DB_URL, settings.ADMIN_TOKEN, settings.DISABLE_AUTH, settings.ENABLE_MCP = saved


def test_mcp_rejects_missing_token_GT_mcp_server(client: TestClient) -> None:
    r = client.post("/mcp/", json=_INIT, headers=_ACCEPT)
    assert r.status_code == 401
    assert r.headers.get("www-authenticate") == "Bearer"


def test_mcp_rejects_wrong_token_GT_mcp_server(client: TestClient) -> None:
    r = client.post("/mcp/", json=_INIT, headers={**_ACCEPT, "Authorization": "Bearer nope"})
    assert r.status_code == 401


def test_mcp_rejects_query_token_GT_mcp_server(client: TestClient) -> None:
    """쿼리 토큰은 접근 로그에 남으므로 MCP 경로에선 받지 않는다."""
    r = client.post(f"/mcp/?token={_TOKEN}", json=_INIT, headers=_ACCEPT)
    assert r.status_code == 401


def _post_as(client: TestClient, host: str, origin: str | None = None):
    h = {**_ACCEPT, "Authorization": f"Bearer {_TOKEN}", "Host": host}
    if origin:
        h["Origin"] = origin
    return client.post("/mcp/", json=_INIT, headers=h)


def test_mcp_allows_public_url_host_GT_mcp_server(client: TestClient) -> None:
    """PUBLIC_URL(리버스 프록시) 호스트로 들어온 MCP 요청은 Host 검사에서 막히지 않는다."""
    saved = settings.PUBLIC_URL
    settings.PUBLIC_URL = "https://arachne.example.org"
    try:
        r = _post_as(client, "arachne.example.org", "https://arachne.example.org")
    finally:
        settings.PUBLIC_URL = saved
    assert r.status_code == 200, r.text


def test_mcp_allows_runtime_tunnel_host_GT_mcp_server(client: TestClient) -> None:
    """회귀: ENABLE_TUNNEL 의 trycloudflare 주소는 기동 *후* 정해진다 — 그 Host 도 받아야 한다.

    SDK 의 정적 allowed_hosts 는 앱 구성 시점에 고정돼 터널 Host 를 421 로 거부했다
    (https 로 연 MCP 를 에이전트가 못 쓰던 원인).
    """
    from arachne.main import app

    saved = getattr(app.state, "base_url", None)
    app.state.base_url = "https://kay-gif-example.trycloudflare.com"
    try:
        r = _post_as(client, "kay-gif-example.trycloudflare.com")
    finally:
        app.state.base_url = saved
    assert r.status_code == 200, r.text


def test_mcp_rejects_unknown_host_GT_mcp_server(client: TestClient) -> None:
    """DNS-rebinding 방어: 공개 주소로 등록되지 않은 Host·Origin 은 토큰이 맞아도 421."""
    assert _post_as(client, "evil.example.com").status_code == 421
    assert _post_as(client, "127.0.0.1:8000", "http://evil.example.com").status_code == 421


@pytest.mark.parametrize(
    "auth_header",
    [{"Authorization": f"Bearer {_TOKEN}"}, {"X-Admin-Token": _TOKEN}],
)
def test_mcp_accepts_admin_token_GT_mcp_server(client: TestClient, auth_header: dict[str, str]) -> None:
    r = client.post("/mcp/", json=_INIT, headers={**_ACCEPT, **auth_header})
    assert r.status_code == 200, r.text
    assert "arachne" in r.text  # initialize 응답의 serverInfo.name
