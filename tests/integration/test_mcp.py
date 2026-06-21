"""MCP 에이전트 제어(S0) 통합 테스트 — GT-mcp.

specs/18: 라이브 파이프(specs/17)를 MCP 도구로 노출. S0=읽기전용.
  - list_recipes(site_id)  : 사람이 만든 레시피 목록
  - run_recipe(op, id)     : 저장된 레시피 실행(액션 생성 없음) — host allowlist 강제
  - get_result(op)         : 세션 결과 회수
가드레일(코드+게이트 강제): host allowlist(기본 거부) · script/eval 미노출 · S3 팬아웃 금지.

이 파일은 ASDD 게이트(spec-as-test)다. 구현(adapters/mcp, domain/mcp_policy)은 실행자가
이 계약을 green으로 만든다.
"""
import asyncio
import os

import pytest

from arachne.adapters.session_registry import SESSIONS
from arachne.adapters.store.db import init_db
from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository
from arachne.config import settings
from arachne.domain import mcp_policy
from arachne.adapters.mcp import tools as mcp_tools
from arachne.adapters.mcp.tools import MCPPolicyError


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    db_path = "test_mcp.db"
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)
    settings.DB_URL = f"sqlite:///{db_path}"
    asyncio.run(init_db(settings.DB_URL))
    yield
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)


def _repo() -> SqliteCollectionRepository:
    return SqliteCollectionRepository(settings.DB_URL)


async def _seed_recipe(host: str, recipe_id: str = "rcp_mcp_1") -> str:
    """site_id에 귀속된 레시피 1건 저장 후 site_id 반환."""
    repo = _repo()
    site_id = await repo.resolve_site(host)
    assert site_id, "site_id 자동 매핑 실패"
    steps = [
        {"action": "swipe", "selector": ".list", "direction": "left", "times": 1},
        {"action": "extract", "selector": ".item", "fields": ["text"]},
    ]
    await repo.save_recipe(
        recipe_id=recipe_id, site_id=site_id, host=host, name="mcp-rcp",
        steps=steps, extract=None, op_id="op_seed",
    )
    return site_id


def test_mcp_s0_roundtrip_GT_mcp(monkeypatch):
    """GT-mcp: S0 라운드트립 — 허용 호스트 레시피를 list→run→get_result.

    run_recipe는 액션을 *생성*하지 않고 저장된 steps를 세션 큐에 발행한다.
    """
    host = "mcp-allow.example.com"
    op = "op_mcp_round"
    # allowlist에 호스트 포함(런타임 오버라이드: 모듈 속성 교체)
    monkeypatch.setattr(mcp_policy, "MCP_HOST_ALLOWLIST", frozenset({host}))

    async def _run():
        site_id = await _seed_recipe(host)
        repo = _repo()
        # list_recipes(site_id) → 시드한 레시피가 보인다
        listed = await mcp_tools.list_recipes(site_id, repo=repo)
        ids = [r["recipe_id"] for r in listed]
        assert "rcp_mcp_1" in ids, "MCP list_recipes가 레시피를 못 봄"
        # run_recipe → steps(2개)가 세션 큐에 발행된다(액션 생성 아님)
        res = await mcp_tools.run_recipe(op, "rcp_mcp_1", repo=repo)
        assert res["enqueued"] == 2, f"발행 step 수 불일치: {res}"
        drained = SESSIONS.drain(op)
        assert len(drained) == 2, "세션 큐에 step 미발행"
        assert all(c.get("cmd") == "action" for c in drained), "타입 액션으로 발행 안 됨"
        # get_result → 세션 상태 반환
        status = await mcp_tools.get_result(op)
        assert isinstance(status, dict) and "connected" in status

    asyncio.run(_run())


def test_mcp_allowlist_rejects_GT_mcp(monkeypatch):
    """GT-mcp: allowlist 밖 호스트 레시피는 run_recipe가 거부(기본 거부·opt-in 경계)."""
    host = "mcp-deny.example.com"
    op = "op_mcp_deny"
    # allowlist 비움 → 전부 거부
    monkeypatch.setattr(mcp_policy, "MCP_HOST_ALLOWLIST", frozenset())

    async def _run():
        await _seed_recipe(host, recipe_id="rcp_deny")
        repo = _repo()
        with pytest.raises(MCPPolicyError):
            await mcp_tools.run_recipe(op, "rcp_deny", repo=repo)
        # 거부 시 세션 큐에 아무것도 발행되지 않아야 함
        assert SESSIONS.drain(op) == [], "거부됐는데 명령이 발행됨(가드 누수)"

    asyncio.run(_run())


def test_mcp_surface_has_no_script_GT_mcp():
    """GT-mcp: MCP 도구 표면에 script/eval 미노출(specs/18 §0 경계).

    S0 도구 모듈에 eval/exec/new Function 류가 없어야 하고,
    화이트리스트 어휘 상수에도 script가 없어야 한다.
    """
    import inspect

    from arachne.domain.actions import ALLOWED_ACTIONS

    assert "script" not in ALLOWED_ACTIONS, "화이트리스트에 script 포함(경계 위반)"
    src = inspect.getsource(mcp_tools)
    for forbidden in ("eval(", "exec(", "new Function"):
        assert forbidden not in src, f"MCP 표면에 금지 토큰 노출: {forbidden}"
