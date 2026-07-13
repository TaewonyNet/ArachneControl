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
            await mcp_tools.action("op_x", {"action": "click", "selector": ".a"})
        # 연결 후 → 발행
        await mcp_tools.connect("op_x")
        res = await mcp_tools.action("op_x", {"action": "click", "selector": ".a"})
        assert res["enqueued"] == 1, f"액션 발행 실패: {res}"
        drained = SESSIONS.drain("op_x")
        assert len(drained) == 1 and drained[0]["cmd"] == "action"
        await mcp_tools.disconnect("op_x")
        # disconnect 후 → 다시 미연결
        with pytest.raises(MCPPolicyError):
            await mcp_tools.action("op_x", {"action": "click", "selector": ".a"})

    asyncio.run(_run())


def test_mcp_action_rate_limit_GT_mcp_conc(monkeypatch):
    """GT-mcp-conc: 연속 action이 MCP_ACTION_MIN_INTERVAL_S 미만이면 거부(rate-limit)."""
    monkeypatch.setattr(mcp_policy, "MCP_ACTION_MIN_INTERVAL_S", 9999.0)

    async def _run():
        await mcp_tools.connect("op_r")
        await mcp_tools.action("op_r", {"action": "click", "selector": ".a"})  # 첫 발은 통과
        with pytest.raises(MCPPolicyError):  # 즉시 두 번째 → 간격 미달
            await mcp_tools.action("op_r", {"action": "click", "selector": ".a"})

    asyncio.run(_run())


def test_mcp_op_ttl_GT_mcp_conc(monkeypatch):
    """GT-mcp-conc: 세션 TTL(MCP_OP_TTL_S) 경과 후 action 거부(만료)."""
    monkeypatch.setattr(mcp_policy, "MCP_OP_TTL_S", 0)  # 즉시 만료
    monkeypatch.setattr(mcp_policy, "MCP_ACTION_MIN_INTERVAL_S", 0.0)

    async def _run():
        await mcp_tools.connect("op_t")
        with pytest.raises(MCPPolicyError):  # connected_at 직후라도 TTL=0이면 만료
            await mcp_tools.action("op_t", {"action": "click", "selector": ".a"})

    asyncio.run(_run())


def test_mcp_s1_rejects_script_GT_mcp_conc(monkeypatch):
    """GT-mcp-conc: S1 action은 화이트리스트만 — script/eval 류는 거부(경계 §0)."""
    monkeypatch.setattr(mcp_policy, "MCP_ACTION_MIN_INTERVAL_S", 0.0)

    async def _run():
        await mcp_tools.connect("op_s")
        with pytest.raises(MCPPolicyError):
            await mcp_tools.action("op_s", {"action": "script", "code": "alert(1)"})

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
        await mcp_tools.connect("op_auto", repo=repo)
        with pytest.raises(MCPPolicyError):
            await mcp_tools.action("op_auto", {"action": "click", "selector": ".a"})
        await mcp_tools.disconnect("op_auto")

        # allowlist에 포함되면 통과
        monkeypatch.setattr(mcp_policy, "MCP_HOST_ALLOWLIST", frozenset({"auto.example.com"}))
        await mcp_tools.connect("op_auto", repo=repo)
        res = await mcp_tools.action("op_auto", {"action": "click", "selector": ".a"})
        assert res["enqueued"] == 1, f"자동 바인딩된 host가 allowlist에 있는데도 거부됨: {res}"

    asyncio.run(_run())
