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


def test_mcp_tutorial_part3_localhost_tab_allowed_by_default_GT_mcp(monkeypatch):
    """GT-mcp: 튜토리얼 3부 재현 — 데이터를 저장한 localhost 탭도 기본 설정으로 에이전트가 제어한다.

    회귀(QA 2026-12-09): connect 가 마지막 수집 주소의 host(localhost)로 묶이는데 허용 목록을 채울
    방법이 없어 observe·click·extract·run_recipe 가 전부 'host 비허용' 이었다. 이제 설정
    MCP_HOST_ALLOWLIST(기본 localhost,127.0.0.1,::1)로 열리고, 비우면 다시 전부 거부한다.
    """
    from arachne.domain.schemas import ClientMeta, CollectionEnvelope

    monkeypatch.setattr(mcp_policy, "MCP_HOST_ALLOWLIST", frozenset())   # 코드 고정 목록은 비어 있음
    monkeypatch.setattr(settings, "MCP_HOST_ALLOWLIST", mcp_policy.DEFAULT_HOSTS)
    op = "op_tut3"

    async def _run():
        repo = _repo()
        await repo.upsert(CollectionEnvelope(
            task_id="t_tut3", stage="script", target="localhost",
            collected_at="2026-12-09T00:00:00+00:00", payload={"k": 1},
            client_meta=ClientMeta(url="http://localhost:8000/tutorial/shop.html", ua="t"),
            op_id=op, client_id="c"), status="stored")
        await mcp_tools.connect(op, repo=repo)
        res = await mcp_tools.action(op, {"action": "click", "selector": "#more"}, wait_s=0)
        assert res["enqueued"] == 1, f"localhost 탭인데 거부됨: {res}"
        await mcp_tools.disconnect(op)
        SESSIONS.drain(op)

        await _seed_recipe("localhost", recipe_id="rcp_tut3")
        rows = await mcp_tools.list_recipes(repo=repo)          # site_id 없이도 목록(host 포함)
        assert any(r["recipe_id"] == "rcp_tut3" and r["host"] == "localhost" for r in rows)
        ran = await mcp_tools.run_recipe(op, "rcp_tut3", repo=repo)
        assert ran["enqueued"] == 2, f"localhost 레시피 실행 거부: {ran}"
        SESSIONS.drain(op)

        # 운영자가 목록을 비우면 다시 전부 거부(기본 거부로 되돌릴 수 있음)
        monkeypatch.setattr(settings, "MCP_HOST_ALLOWLIST", "")
        with pytest.raises(MCPPolicyError):
            await mcp_tools.run_recipe(op, "rcp_tut3", repo=repo)
        assert SESSIONS.drain(op) == []

    asyncio.run(_run())


def test_mcp_run_recipe_includes_saved_extract_GT_mcp(monkeypatch):
    """GT-mcp: run_recipe 는 저장된 추출(extract)까지 실행한다(UI 불러오기와 같은 순서: steps 다음 extract).

    회귀(QA 2026-12-09): UI 가 추출을 steps 와 따로 저장하는데 run_recipe 가 steps 만 발행해,
    오류 없이 끝나지만 아무것도 수집되지 않았다.
    """
    monkeypatch.setattr(settings, "MCP_HOST_ALLOWLIST", mcp_policy.DEFAULT_HOSTS)
    op = "op_rcp_extract"

    async def _run():
        repo = _repo()
        site_id = await repo.resolve_site("localhost")
        await repo.save_recipe(
            recipe_id="rcp_with_extract", site_id=site_id, host="localhost", name="더보기+추출",
            steps=[{"action": "click", "selector": "#more"}, {"action": "wait", "selector": "a.name", "count": 10}],
            extract={"action": "extract", "selector": "a.name", "fields": ["text", "href"]},
            op_id="op_seed",
        )
        res = await mcp_tools.run_recipe(op, "rcp_with_extract", repo=repo)
        assert res["enqueued"] == 3, f"추출 단계가 빠짐: {res}"
        actions = [c["spec"]["action"] for c in SESSIONS.drain(op)]
        assert actions == ["click", "wait", "extract"], actions

    asyncio.run(_run())


def test_mcp_frame_cross_origin_rejected_GT_mcp(monkeypatch):
    """GT-mcp: MCP action·run_recipe 도 HTTP 경로처럼 frame_* 의 다른 출처 대상을 서버에서 거부한다(specs/22 §6)."""
    from arachne.domain.schemas import ClientMeta, CollectionEnvelope

    monkeypatch.setattr(settings, "MCP_HOST_ALLOWLIST", mcp_policy.DEFAULT_HOSTS)
    op = "op_frame_x"

    async def _run():
        repo = _repo()
        await repo.upsert(CollectionEnvelope(
            task_id="t_frame_x", stage="script", target="localhost",
            collected_at="2026-12-16T00:00:00+00:00", payload={"k": 1},
            client_meta=ClientMeta(url="http://localhost:8000/tutorial/shop.html", ua="t"),
            op_id=op, client_id="c"), status="stored")
        await mcp_tools.connect(op, repo=repo)
        with pytest.raises(MCPPolicyError, match="cross-origin"):
            await mcp_tools.action(op, {"action": "frame_tour", "urls": ["item/1", "http://evil.example/x"],
                                        "selector": "h1", "fields": ["text"]}, wait_s=0, repo=repo)
        assert SESSIONS.drain(op) == []
        res = await mcp_tools.action(op, {"action": "frame_extract", "url": "http://localhost:8000/tutorial/item/1",
                                          "selector": "h1", "fields": ["text"]}, wait_s=0, repo=repo)
        assert res["enqueued"] == 1
        SESSIONS.drain(op)
        await mcp_tools.disconnect(op)

        site_id = await repo.resolve_site("localhost")
        await repo.save_recipe(recipe_id="rcp_frame_x", site_id=site_id, host="localhost", name="x",
                               steps=[{"action": "frame_extract", "url": "http://evil.example/x", "selector": "h1", "fields": ["text"]}],
                               extract=None, op_id="op_seed")
        with pytest.raises(MCPPolicyError, match="cross-origin"):
            await mcp_tools.run_recipe(op, "rcp_frame_x", repo=repo)
        assert SESSIONS.drain(op) == []

    asyncio.run(_run())
