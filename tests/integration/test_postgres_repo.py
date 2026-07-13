# -*- coding: utf-8 -*-
"""GT-store-pg: PostgresCollectionRepository — SQLite와 동일 계약(specs/30 §D-pg-optional).

opt-in 의존성(`arachne[postgres]`)과 실제 접속 가능한 PostgreSQL이 필요하다. 둘 중 하나라도
없으면 스킵(라이브 사이트 수집처럼 사람 승인이 필요한 게 아니라 순수 환경 문제라 자동 스킵 —
`@pytest.mark.live`와 달리 addopts로 기본 제외하지 않는다). 대상 DSN은 `ARACHNE_PG_TEST_DSN`
환경변수(기본값: `postgresql://postgres:postgres@localhost:5432/postgres`).

로컬에서 실행하려면 예:
  docker run -d --rm -e POSTGRES_PASSWORD=postgres -p 5432:5432 postgres:16-alpine
  ARACHNE_PG_TEST_DSN=postgresql://postgres:postgres@localhost:5432/postgres uv run pytest -m postgres
"""
import asyncio
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

asyncpg = pytest.importorskip("asyncpg", reason="arachne[postgres] extra(asyncpg) 미설치 — 스킵")

from arachne.adapters.store.db import init_db, get_pg_pool  # noqa: E402
from arachne.adapters.store.postgres_repo import PostgresCollectionRepository  # noqa: E402
from arachne.domain.schemas import CollectionEnvelope, ClientMeta  # noqa: E402

_DSN = os.environ.get("ARACHNE_PG_TEST_DSN", "postgresql://postgres:postgres@localhost:5432/postgres")


def _pg_reachable() -> bool:
    async def _probe() -> bool:
        try:
            conn = await asyncpg.connect(dsn=_DSN, timeout=2)
        except Exception:
            return False
        await conn.close()
        return True
    return asyncio.run(_probe())


pytestmark = pytest.mark.postgres

if not _pg_reachable():
    pytest.skip(f"PostgreSQL 접속 불가({_DSN}) — ARACHNE_PG_TEST_DSN으로 지정 가능. 스킵.",
                allow_module_level=True)


@pytest.fixture(autouse=True)
def _clean_tables():
    """테스트 간 격리 — 매 테스트 전후 관련 테이블을 비운다(스키마는 유지)."""
    async def _truncate():
        pool = await get_pg_pool(_DSN)
        async with pool.acquire() as conn:
            await conn.execute(
                "TRUNCATE collections, operators, clients, sites, site_hosts, "
                "trials, recipes, targets RESTART IDENTITY"
            )
    asyncio.run(init_db(_DSN))
    asyncio.run(_truncate())
    yield
    asyncio.run(_truncate())


def _repo() -> PostgresCollectionRepository:
    return PostgresCollectionRepository(_DSN)


def test_pg_upsert_get_stats_roundtrip_GT_store_pg():
    """GT-store-pg: upsert→get 라운드트립 + (task_id,stage) 멱등 + stats 카운트(SQLite GT-2와 동일 계약)."""
    repo = _repo()
    task_id = str(uuid4())

    async def _run():
        env1 = CollectionEnvelope(
            task_id=task_id, stage="action", target="pg.example.com",
            collected_at=datetime.now(timezone.utc), payload={"n": 10},
            client_meta=ClientMeta(url="https://pg.example.com", ua="pytest"),
            op_id="op_pg_store", client_id="c_pg_store",
        )
        await repo.upsert(env1)
        records = await repo.get(task_id)
        assert len(records) == 1 and records[0].payload == {"n": 10}

        env2 = CollectionEnvelope(
            task_id=task_id, stage="action", target="pg.example.com",
            collected_at=datetime.now(timezone.utc), payload={"n": 20},
            client_meta=ClientMeta(url="https://pg.example.com", ua="pytest"),
            op_id="op_pg_store", client_id="c_pg_store",
        )
        await repo.upsert(env2)
        after = await repo.get(task_id)
        assert len(after) == 1, f"(task_id,stage) 멱등 위반 — 중복 삽입됨: {len(after)}건"
        assert after[0].payload == {"n": 20}, "갱신된 payload가 반영 안 됨"

        env_script = CollectionEnvelope(
            task_id=task_id, stage="script", target="pg.example.com",
            collected_at=datetime.now(timezone.utc), payload={"title": "t"},
            client_meta=ClientMeta(url="https://pg.example.com", ua="pytest"),
            op_id="op_pg_store", client_id="c_pg_store",
        )
        await repo.upsert(env_script)
        both = await repo.get(task_id)
        assert len(both) == 2, "2단계(action+script) 저장 안 됨"

        stats = await repo.stats()
        assert stats["pg.example.com"]["action"] == 1
        assert stats["pg.example.com"]["script"] == 1

    asyncio.run(_run())


def test_pg_identity_and_site_surface_GT_store_pg():
    """GT-store-pg: operator/client/site/target/recipe — SQLite 쪽과 동일 메서드 계약 실동작."""
    repo = _repo()

    async def _run():
        op_id = await repo.issue_operator(label="pg-identity")
        assert op_id.startswith("op_")

        p1 = await repo.upsert_client(op_id, "client_pg_x", {"ua": "pytest"})
        assert p1.is_new is True and p1.seen_count == 1
        p2 = await repo.upsert_client(op_id, "client_pg_x", {"ua": "pytest"})
        assert p2.is_new is False and p2.seen_count == 2, "재방문 seen_count++ 안 됨"

        site_id = await repo.resolve_site("pg-identity.example.com")
        assert site_id and site_id.startswith("s_")
        # 같은 hostname 재조회는 같은 site_id(불변 인덱스)
        site_id_2 = await repo.resolve_site("pg-identity.example.com")
        assert site_id_2 == site_id, "동일 hostname이 다른 site_id로 재매핑됨(불변식 위반)"

        tgt = await repo.add_target("pg-identity.example.com", ".item", ["text", "href"])
        assert tgt["selector"] == ".item"
        listed = await repo.list_targets()
        assert any(t["host"] == "pg-identity.example.com" for t in listed)

        rec = await repo.save_recipe(
            "rcp_pg_x", site_id, "pg-identity.example.com", "pg 레시피",
            [{"action": "scroll", "to": "bottom"}], {"action": "extract", "selector": ".item", "fields": ["text"]},
            op_id,
        )
        assert rec["recipe_id"] == "rcp_pg_x"
        got_rec = await repo.get_recipe("rcp_pg_x")
        assert got_rec is not None and got_rec["steps"][0]["action"] == "scroll"
        assert got_rec["extract"]["selector"] == ".item"

        deleted = await repo.delete_recipe("rcp_pg_x")
        assert deleted is True
        assert await repo.get_recipe("rcp_pg_x") is None

    asyncio.run(_run())


def test_pg_purge_older_than_and_reprocess_GT_store_pg():
    """GT-store-pg: purge_older_than(N)·reprocess_received가 SQLite와 동일 계약으로 동작."""
    repo = _repo()

    async def _run():
        old_id, fresh_id = str(uuid4()), str(uuid4())
        env_old = CollectionEnvelope(
            task_id=old_id, stage="script", target="pg-purge.example.com",
            collected_at=datetime.now(timezone.utc), payload={"k": 1},
            client_meta=ClientMeta(url="https://pg-purge.example.com", ua="t"),
            op_id="op_pg_purge", client_id="c_pg_purge",
        )
        await repo.upsert(env_old, status="received")
        pool = await get_pg_pool(_DSN)
        old_ts = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
        async with pool.acquire() as conn:
            await conn.execute("UPDATE collections SET received_at = $1 WHERE task_id = $2", old_ts, old_id)

        env_fresh = CollectionEnvelope(
            task_id=fresh_id, stage="script", target="pg-purge.example.com",
            collected_at=datetime.now(timezone.utc), payload={"k": 2},
            client_meta=ClientMeta(url="https://pg-purge.example.com", ua="t"),
            op_id="op_pg_purge", client_id="c_pg_purge",
        )
        await repo.upsert(env_fresh, status="received")

        # reprocess_received: 'received' 상태 전부 'stored'로
        n = await repo.reprocess_received()
        assert n == 2, f"reprocess_received가 received 2건을 못 잡음: {n}"

        purged = await repo.purge_older_than(30)
        assert purged == 1, f"30일 경과 레코드 1건만 정리돼야: {purged}"
        remaining = await repo.get(fresh_id)
        assert len(remaining) == 1, "최근 레코드가 잘못 삭제됨"
        assert await repo.get(old_id) == [], "오래된 레코드가 정리 안 됨"

        assert await repo.purge_older_than(0) == 0, "days<=0인데 삭제 발생(안전 기본 위반)"

    asyncio.run(_run())
