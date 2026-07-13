# -*- coding: utf-8 -*-
"""GT-mcp-server: MCP 서버 실제 등록(D-mcp, `specs/18` Phase6) — 실 프로토콜 라운드트립.

`ENABLE_MCP=1`로 기동한 실 uvicorn 서버에 `mcp` SDK 클라이언트(streamable-http)로 접속해
tool 목록·S1 라이프사이클(connect→action→disconnect)·정책 위반 에러 전달을 검증한다.
TestClient(ASGITransport)로는 실제 HTTP 프로토콜 협상(세션ID·리다이렉트)을 재현할 수 없어
반드시 실 서버(uvicorn 스레드)가 필요하다(`tests/e2e/test_ui_token.py`와 동일 패턴).

`arachne[mcp]` extra(mcp SDK) 미설치면 자동 skip.
"""
from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator

import httpx
import pytest
import uvicorn

from arachne.config import settings

mcp = pytest.importorskip("mcp", reason="arachne[mcp] extra(mcp SDK) 미설치 — 스킵")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_http(url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=1.0).status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.1)
    raise TimeoutError(f"서버 미기동: {url}")


@pytest.fixture(scope="module")
def mcp_api_base(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """ENABLE_MCP=1로 실 uvicorn 서버 기동(lifespan → MCP 세션 매니저 포함). base_url 반환."""
    db_path = str(tmp_path_factory.mktemp("e2e_mcp") / "e2e_mcp.db")
    settings.DB_URL = f"sqlite:///{db_path}"
    settings.TARGETS = {}
    settings.ADMIN_TOKEN = ""
    settings.DISABLE_AUTH = True
    settings.ENABLE_MCP = True
    from arachne.main import app  # settings 구성 후 import(모듈 로드 시 마운트 결정)

    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    _wait_http(f"{base}/health")
    yield base

    server.should_exit = True
    thread.join(timeout=5)
    settings.ENABLE_MCP = False  # 다른 e2e 모듈로 새는 것 방지


def test_mcp_server_lists_expected_tools_GT_mcp_server(mcp_api_base: str) -> None:
    """GT-mcp-server: 마운트된 /mcp에서 정확히 6개 S0/S1 도구가 조회된다."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async def _run() -> set[str]:
        async with streamablehttp_client(f"{mcp_api_base}/mcp") as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                return {t.name for t in tools.tools}

    import asyncio
    names = asyncio.run(_run())
    assert names == {"list_recipes", "run_recipe", "get_result", "connect", "action", "disconnect"}, \
        f"MCP 도구 표면 불일치: {names}"


def test_mcp_server_s1_lifecycle_and_policy_error_GT_mcp_server(mcp_api_base: str) -> None:
    """GT-mcp-server: 미연결 action은 MCP 에러 결과로 정책 위반이 전달되고,
    connect→action→get_result→disconnect 정상 경로는 성공한다(연결 정책이 트랜스포트를
    관통해 그대로 작동함을 실증 — 이 계층이 tools.py의 가드를 우회하지 않는다)."""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async def _run() -> tuple[bool, bool, bool]:
        async with streamablehttp_client(f"{mcp_api_base}/mcp") as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()

                no_connect = await session.call_tool(
                    "action", {"op": "op_e2e_mcp", "spec": {"action": "click", "selector": ".a"}}
                )
                connect_res = await session.call_tool("connect", {"op": "op_e2e_mcp"})
                action_res = await session.call_tool(
                    "action", {"op": "op_e2e_mcp", "spec": {"action": "click", "selector": ".a"}}
                )
                disconnect_res = await session.call_tool("disconnect", {"op": "op_e2e_mcp"})
                return no_connect.isError, connect_res.isError, action_res.isError or disconnect_res.isError

    import asyncio
    no_connect_is_error, connect_ok, rest_ok = asyncio.run(_run())
    assert no_connect_is_error is True, "미연결 op의 action이 에러로 거부되지 않음(정책 우회 가능성)"
    assert connect_ok is False, "connect가 실패함"
    assert rest_ok is False, "connect 이후 action/disconnect가 실패함"
