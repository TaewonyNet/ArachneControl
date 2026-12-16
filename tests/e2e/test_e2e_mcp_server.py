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


def _transport(url: str):
    """streamable-http 클라이언트 — mcp 2.x(`streamable_http_client`, 2-튜플)·1.x(3-튜플) 공통."""
    import mcp.client.streamable_http as sh

    client = getattr(sh, "streamable_http_client", None) or sh.streamablehttp_client
    return client(url)


def _is_error(result: object) -> bool:
    """CallToolResult 오류 플래그 — mcp 2.x `is_error` · 1.x `isError`."""
    return bool(getattr(result, "is_error", getattr(result, "isError", False)))


def test_mcp_server_lists_expected_tools_GT_mcp_server(mcp_api_base: str) -> None:
    """GT-mcp-server: 마운트된 /mcp에서 정확히 7개 S0/S1 도구가 조회된다."""
    from mcp import ClientSession

    async def _run() -> set[str]:
        async with _transport(f"{mcp_api_base}/mcp") as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                return {t.name for t in tools.tools}

    import asyncio
    names = asyncio.run(_run())
    assert names == {"list_sessions", "list_recipes", "run_recipe", "get_result", "connect", "action", "disconnect"}, \
        f"MCP 도구 표면 불일치: {names}"


def test_mcp_server_s1_lifecycle_and_policy_error_GT_mcp_server(mcp_api_base: str) -> None:
    """GT-mcp-server: 미연결 action은 MCP 에러 결과로 정책 위반이 전달되고,
    connect→action→get_result→disconnect 정상 경로는 성공한다(연결 정책이 트랜스포트를
    관통해 그대로 작동함을 실증 — 이 계층이 tools.py의 가드를 우회하지 않는다)."""
    from mcp import ClientSession

    async def _run() -> tuple[bool, bool, bool]:
        async with _transport(f"{mcp_api_base}/mcp") as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as session:
                await session.initialize()

                no_connect = await session.call_tool(
                    "action", {"op": "op_e2e_mcp", "spec": {"action": "click", "selector": ".a"}}
                )
                connect_res = await session.call_tool("connect", {"op": "op_e2e_mcp"})
                action_res = await session.call_tool(
                    "action",
                    {"op": "op_e2e_mcp", "spec": {"action": "click", "selector": ".a"}, "wait_s": 0},
                )
                disconnect_res = await session.call_tool("disconnect", {"op": "op_e2e_mcp"})
                reason = " ".join(getattr(c, "text", "") for c in no_connect.content)
                assert "connect" in reason, f"정책 거부 사유가 클라이언트에 전달되지 않음: {reason!r}"
                return (_is_error(no_connect), _is_error(connect_res),
                        _is_error(action_res) or _is_error(disconnect_res))

    import asyncio
    no_connect_is_error, connect_ok, rest_ok = asyncio.run(_run())
    assert no_connect_is_error is True, "미연결 op의 action이 에러로 거부되지 않음(정책 우회 가능성)"
    assert connect_ok is False, "connect가 실패함"
    assert rest_ok is False, "connect 이후 action/disconnect가 실패함"


def _payload(result: object) -> dict:
    """CallToolResult → dict(구조화 결과 우선, 없으면 텍스트 JSON)."""
    import json as _json

    sc = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
    if isinstance(sc, dict):
        return sc.get("result", sc) if set(sc) == {"result"} else sc
    return _json.loads(result.content[0].text)  # type: ignore[attr-defined]


def test_mcp_agent_flow_on_real_tab_GT_mcp_server(mcp_api_base: str, browser_page) -> None:
    """GT-mcp-server: 에이전트 경로 실증 — 실제 탭에서 list_sessions→connect→observe→click→extract.

    회귀 대상: (1) 연결 탭/op 를 찾을 길이 없었다 (2) action 이 결과를 돌려주지 않았다
    (3) connect 10초 뒤 로더가 20초 간격으로 느려져 액션이 늦게 실행됐다 (4) 셀렉터를 추측해야 했다.
    """
    import asyncio

    from mcp import ClientSession

    shop = f"{mcp_api_base}/tutorial/shop.html"
    op = "op_e2e_agent"

    async def _run() -> dict:
        async with _transport(f"{mcp_api_base}/mcp") as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()

                async def call(name: str, args: dict) -> dict:
                    res = await session.call_tool(name, args)
                    assert not _is_error(res), f"{name} 실패: {res}"
                    return _payload(res)

                rows = await call("list_sessions", {})
                rows = rows if isinstance(rows, list) else rows.get("result", rows)
                mine = [r for r in rows if r["op"] == op]
                assert mine and mine[0]["url"].endswith("/tutorial/shop.html"), rows
                await call("connect", {"op": op})
                await asyncio.sleep(11)  # ADMIN_IDLE_SECONDS(10) 경과 — 그래도 느려지면 안 된다
                obs = await call("action", {"op": op, "spec": {"action": "observe"}})
                assert obs["done"], obs
                lists = {g["selector"]: g["count"] for g in obs["result"]["lists"]}
                assert lists.get("a.name") == 5, lists
                assert any(b["selector"] == "#more" for b in obs["result"]["buttons"]), obs
                await asyncio.sleep(1.6)
                clk = await call("action", {"op": op, "spec": {"action": "click", "selector": "#more"}})
                assert clk["done"] and clk["result"]["found"] == 1, clk
                await asyncio.sleep(1.6)
                ext = await call("action", {"op": op, "spec": {
                    "action": "extract", "selector": "a.name", "fields": ["text"]}, "wait_s": 15})
                await call("disconnect", {"op": op})
                return ext

    with browser_page() as page:
        page.goto(shop, wait_until="load")
        page.add_script_tag(url=f"{mcp_api_base}/agent/loader.v2.js?op={op}")
        page.wait_for_timeout(2500)  # 첫 폴링(탭 주소 등록)
        # Playwright sync API 가 이 스레드에 이벤트 루프를 돌리므로 MCP 클라이언트는 별도 스레드에서.
        # 그동안 페이지(로더)는 브라우저 프로세스에서 계속 폴링한다.
        from concurrent.futures import ThreadPoolExecutor

        with ThreadPoolExecutor(1) as ex:
            fut = ex.submit(asyncio.run, _run())
            while not fut.done():
                page.wait_for_timeout(200)
            ext = fut.result()
    assert ext["done"] and ext["result"]["count"] == 10, ext
    names = [i["value"] for i in ext["result"]["sample"]]
    assert any("가죽 필통" in n for n in names), names  # 더보기 뒤에 숨어 있던 상품
