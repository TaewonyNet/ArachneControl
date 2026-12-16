"""MCP S1(단발 액션) 가드레일 테스트 — GT-mcp-conc.

specs/18 §1·§7.1: connect→action→disconnect 라이프사이클.
가드레일(코드+게이트 강제):
  - 동시성 상한 MCP_MAX_CONCURRENT (초과 connect 거부 = S3 팬아웃 차단)
  - action rate-limit MCP_ACTION_MIN_INTERVAL_S
  - op TTL MCP_OP_TTL_S
  - 화이트리스트(script/eval 거부)

ASDD 게이트(spec-as-test). 구현(adapters/mcp/tools.py S1 확장)은 실행자가 green으로 만든다.
"""
import asyncio
import os

import pytest

from arachne.adapters.mcp import tools as mcp_tools
from arachne.adapters.mcp.tools import MCPPolicyError
from arachne.adapters.session_registry import SESSIONS
from arachne.config import settings
from arachne.domain import mcp_policy


@pytest.fixture(autouse=True)
def _reset_holder():
    """전역 MCP 홀더를 테스트마다 초기화(동시성 카운트 누수 방지)."""
    holder = getattr(mcp_tools, "_HOLDER", None)
    if holder is not None:
        holder._active.clear()
    yield
    if holder is not None:
        holder._active.clear()


def test_mcp_concurrency_limit_GT_mcp_conc(monkeypatch):
    """GT-mcp-conc: connect가 MCP_MAX_CONCURRENT 초과 시 거부(S3 팬아웃 구조적 차단).

    상한까지는 허용, 초과는 MCPPolicyError. disconnect로 자리 비면 다시 허용.
    """
    monkeypatch.setattr(mcp_policy, "MCP_MAX_CONCURRENT", 2)

    async def _run():
        await mcp_tools.connect("op_a")
        await mcp_tools.connect("op_b")
        with pytest.raises(MCPPolicyError):       # 상한 초과
            await mcp_tools.connect("op_c")
        await mcp_tools.disconnect("op_a")        # 자리 반납
        await mcp_tools.connect("op_c")           # 이제 허용
        with pytest.raises(MCPPolicyError):       # 다시 초과
            await mcp_tools.connect("op_d")

    asyncio.run(_run())


def test_mcp_action_lifecycle_GT_mcp_conc(monkeypatch):
    """GT-mcp-conc: connect 후 action 발행 → 큐 적재. 미연결 op의 action은 거부."""
    monkeypatch.setattr(mcp_policy, "MCP_ACTION_MIN_INTERVAL_S", 0.0)

    async def _run():
        # 미연결 op → 거부
        with pytest.raises(MCPPolicyError):
            await mcp_tools.action("op_x", {"action": "click", "selector": ".a"}, wait_s=0)
        # 연결 후 → 발행
        await mcp_tools.connect("op_x")
        res = await mcp_tools.action("op_x", {"action": "click", "selector": ".a"}, wait_s=0)
        assert res["enqueued"] == 1, f"액션 발행 실패: {res}"
        drained = SESSIONS.drain("op_x")
        assert len(drained) == 1 and drained[0]["cmd"] == "action"
        await mcp_tools.disconnect("op_x")
        # disconnect 후 → 다시 미연결
        with pytest.raises(MCPPolicyError):
            await mcp_tools.action("op_x", {"action": "click", "selector": ".a"}, wait_s=0)

    asyncio.run(_run())


def test_mcp_action_rate_limit_GT_mcp_conc(monkeypatch):
    """GT-mcp-conc: 연속 action이 MCP_ACTION_MIN_INTERVAL_S 미만이면 거부(rate-limit)."""
    monkeypatch.setattr(mcp_policy, "MCP_ACTION_MIN_INTERVAL_S", 9999.0)

    async def _run():
        await mcp_tools.connect("op_r")
        await mcp_tools.action("op_r", {"action": "click", "selector": ".a"}, wait_s=0)  # 첫 발은 통과
        with pytest.raises(MCPPolicyError):  # 즉시 두 번째 → 간격 미달
            await mcp_tools.action("op_r", {"action": "click", "selector": ".a"}, wait_s=0)

    asyncio.run(_run())


def test_mcp_first_action_allowed_right_after_boot_GT_mcp_conc(monkeypatch):
    """GT-mcp-conc: 갓 부팅한 호스트(monotonic 값 < 간격)에서도 첫 액션은 통과해야 한다.

    회귀: last_action_at 초기값 0.0과 비교해 CI 러너(uptime 수십 초)에서 첫 발까지 거부됐다.
    """
    monkeypatch.setattr(mcp_policy, "MCP_ACTION_MIN_INTERVAL_S", 9999.0)
    monkeypatch.setattr(mcp_tools.time, "monotonic", lambda: 30.0)  # 부팅 30초 차 재현

    async def _run():
        await mcp_tools.connect("op_boot")
        out = await mcp_tools.action("op_boot", {"action": "click", "selector": ".a"}, wait_s=0)
        assert out == {"op": "op_boot", "action": "click", "enqueued": 1}
        with pytest.raises(MCPPolicyError):  # 두 번째는 여전히 간격 미달
            await mcp_tools.action("op_boot", {"action": "click", "selector": ".a"}, wait_s=0)

    asyncio.run(_run())


def test_mcp_op_ttl_GT_mcp_conc(monkeypatch):
    """GT-mcp-conc: 세션 TTL(MCP_OP_TTL_S) 경과 후 action 거부(만료)."""
    monkeypatch.setattr(mcp_policy, "MCP_OP_TTL_S", 0)  # 즉시 만료
    monkeypatch.setattr(mcp_policy, "MCP_ACTION_MIN_INTERVAL_S", 0.0)

    async def _run():
        await mcp_tools.connect("op_t")
        with pytest.raises(MCPPolicyError):  # connected_at 직후라도 TTL=0이면 만료
            await mcp_tools.action("op_t", {"action": "click", "selector": ".a"}, wait_s=0)

    asyncio.run(_run())


@pytest.fixture
def _repo_db():
    """op→host 자동 바인딩 테스트 전용 임시 DB(수집 이력 시딩 필요)."""
    from arachne.adapters.store.db import init_db
    from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository

    db_path = "test_mcp_s1_repo.db"
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)
    settings.DB_URL = f"sqlite:///{db_path}"
    asyncio.run(init_db(settings.DB_URL))
    yield SqliteCollectionRepository(settings.DB_URL)
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)


def test_mcp_connect_auto_binds_host_from_repo_GT_mcp_conc(monkeypatch, _repo_db):
    """GT-mcp-conc: connect(op, repo=repo)는 host 생략 시 op의 최근 client_meta.url에서
    host를 자동 유도해 바인딩한다(op→host 자동 강제). allowlist 밖이면 action이 거부되고,
    allowlist 안이면 통과한다."""
    from arachne.domain.schemas import ClientMeta, CollectionEnvelope

    monkeypatch.setattr(mcp_policy, "MCP_ACTION_MIN_INTERVAL_S", 0.0)
    repo = _repo_db

    async def _run():
        env = CollectionEnvelope(
            task_id="t_auto_1", stage="script", target="auto.example.com",
            collected_at="2026-07-13T00:00:00+00:00", payload={"k": 1},
            client_meta=ClientMeta(url="https://auto.example.com/list", ua="t"),
            op_id="op_auto", client_id="c")
        await repo.upsert(env, status="stored")

        # host 생략 + repo 제공 → last_client_url에서 자동 유도 → allowlist 밖이면 거부
        monkeypatch.setattr(mcp_policy, "MCP_HOST_ALLOWLIST", frozenset())
        with pytest.raises(MCPPolicyError, match="MCP_HOST_ALLOWLIST"):   # connect 에서 바로 거부
            await mcp_tools.connect("op_auto", repo=repo)
        with pytest.raises(MCPPolicyError):                               # 연결 안 됐으니 action 도 거부
            await mcp_tools.action("op_auto", {"action": "click", "selector": ".a"}, wait_s=0)

        # allowlist에 포함되면 통과
        monkeypatch.setattr(mcp_policy, "MCP_HOST_ALLOWLIST", frozenset({"auto.example.com"}))
        await mcp_tools.connect("op_auto", repo=repo)
        res = await mcp_tools.action("op_auto", {"action": "click", "selector": ".a"}, wait_s=0)
        assert res["enqueued"] == 1, f"자동 바인딩된 host가 allowlist에 있는데도 거부됨: {res}"

    asyncio.run(_run())


def test_mcp_held_op_keeps_loader_fast_GT_mcp_conc():
    """GT-mcp-conc 회귀: MCP 가 점유한 op 는 관리 화면이 없어도 로더에 idle(20초 느린 폴링)을 주지 않는다.

    connect 가 mark_admin 을 1회만 찍어 10초(ADMIN_IDLE_SECONDS) 뒤 idle 로 떨어졌고,
    에이전트가 보낸 액션이 최대 20초 늦게 실행돼 "탭이 멈췄다"로 보였다. disconnect 뒤엔 다시 idle.
    """
    from datetime import datetime, timedelta, timezone

    from fastapi.testclient import TestClient

    from arachne.main import app

    op = "op_mcp_fast_poll"
    asyncio.run(mcp_tools.connect(op))
    SESSIONS._get(op).last_admin = datetime.now(timezone.utc) - timedelta(seconds=60)
    with TestClient(app) as c:
        assert '"idle"' not in c.get(f"/agent/poll.js?op={op}").text
        asyncio.run(mcp_tools.disconnect(op))
        assert '"idle"' in c.get(f"/agent/poll.js?op={op}").text


def test_mcp_action_waits_for_tab_result_GT_mcp_conc():
    """GT-mcp-conc: action 은 탭의 회신을 기다려 그 결과를 돌려준다(get_result 반복 조회 불필요)."""
    op = "op_wait"

    async def scenario() -> dict:
        await mcp_tools.connect(op)

        async def tab_replies() -> None:  # 로더가 폴링 → 실행 → 회신하는 것을 흉내
            await asyncio.sleep(0.5)
            SESSIONS.drain(op)
            SESSIONS.set_result(op, {"action": "click", "verify": {"found": 1, "dom_delta": 12}})

        replier = asyncio.create_task(tab_replies())
        out = await mcp_tools.action(op, {"action": "click", "selector": "#more"}, wait_s=5)
        await replier
        return out

    out = asyncio.run(scenario())
    assert out["done"] is True and out["result"] == {"found": 1, "dom_delta": 12}


def test_mcp_list_sessions_shows_connected_tabs_GT_mcp_conc():
    """GT-mcp-conc: list_sessions 는 폴링 중인 탭의 op·주소를 보여 준다(에이전트가 op 를 찾는 길)."""
    SESSIONS.drain("op_listed", "https://shop.example/list")
    asyncio.run(mcp_tools.connect("op_listed"))
    rows = {r["op"]: r for r in asyncio.run(mcp_tools.list_sessions())}
    assert rows["op_listed"]["url"] == "https://shop.example/list"
    assert rows["op_listed"]["held_by_mcp"] is True
