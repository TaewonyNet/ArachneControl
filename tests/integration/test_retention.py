# -*- coding: utf-8 -*-
"""GT-retention: 데이터 보존정책(specs/08 §3) — 오래된 수집 데이터 정리."""
import asyncio
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from arachne.adapters.store.db import init_db
from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository
from arachne.config import settings
from arachne.domain.schemas import ClientMeta, CollectionEnvelope
from arachne.main import app


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    db_path = "test_retention.db"
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)
    settings.DB_URL = f"sqlite:///{db_path}"
    settings.TARGETS = {}
    asyncio.run(init_db(settings.DB_URL))
    yield
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)


def _repo() -> SqliteCollectionRepository:
    return SqliteCollectionRepository(settings.DB_URL)


async def _seed(task_id: str, received_at: str) -> None:
    """collections 레코드를 직접 삽입(received_at을 임의 과거로 고정하기 위해 upsert 후 UPDATE)."""
    repo = _repo()
    env = CollectionEnvelope(
        task_id=task_id, stage="script", target="retain.example.com",
        collected_at="2026-01-01T00:00:00+00:00", payload={"k": 1},
        client_meta=ClientMeta(url="https://retain.example.com/x", ua="t"),
        op_id="op_retention", client_id="c_retention")
    await repo.upsert(env, status="stored")

    def _run(conn):
        conn.execute("UPDATE collections SET received_at = ? WHERE task_id = ?", (received_at, task_id))
        conn.commit()

    from arachne.adapters.store.db import get_db_session_ctx
    async with get_db_session_ctx(repo.db_url) as conn:
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, _run, conn)


def test_retention_days_validator_rejects_negative_and_garbage_GT_retention():
    """GT-retention: RETENTION_DAYS는 음수/파싱불가 입력을 0(무제한 보존)으로 안전 폴백한다
    (잘못된 env 값으로 데이터가 실수로 몽땅 삭제되는 사고 방지)."""
    from arachne.config import Settings

    assert Settings(RETENTION_DAYS=-5).RETENTION_DAYS == 0
    assert Settings(RETENTION_DAYS="not-a-number").RETENTION_DAYS == 0
    assert Settings(RETENTION_DAYS=30).RETENTION_DAYS == 30


def test_purge_older_than_removes_only_stale_rows_GT_retention():
    """GT-retention: N일 지난 레코드만 삭제, 최근 레코드는 보존."""
    repo = _repo()
    old_id, fresh_id = str(uuid4()), str(uuid4())
    now = datetime.now(timezone.utc)
    old_ts = (now - timedelta(days=40)).isoformat()
    fresh_ts = (now - timedelta(days=1)).isoformat()

    asyncio.run(_seed(old_id, old_ts))
    asyncio.run(_seed(fresh_id, fresh_ts))

    purged = asyncio.run(repo.purge_older_than(30))
    assert purged == 1, f"30일 경과 레코드 1건만 삭제돼야: purged={purged}"

    with TestClient(app) as client:
        r = client.get(f"/api/v1/collect/{old_id}")
        assert r.status_code == 404, "정리된(오래된) 레코드가 여전히 조회됨"
        r2 = client.get(f"/api/v1/collect/{fresh_id}")
        assert r2.status_code == 200, "최근 레코드가 잘못 삭제됨"


def test_purge_zero_days_is_noop_GT_retention():
    """GT-retention: days<=0이면 아무것도 지우지 않는다(안전 기본)."""
    repo = _repo()
    tid = str(uuid4())
    asyncio.run(_seed(tid, (datetime.now(timezone.utc) - timedelta(days=9999)).isoformat()))
    purged = asyncio.run(repo.purge_older_than(0))
    assert purged == 0, f"days<=0인데 삭제됨: {purged}"
    with TestClient(app) as client:
        r = client.get(f"/api/v1/collect/{tid}")
        assert r.status_code == 200, "days<=0인데 레코드가 삭제됨"


def test_admin_purge_endpoint_uses_explicit_days_over_setting_GT_retention(monkeypatch):
    """GT-retention: POST /admin/retention/purge?days=N은 서버 RETENTION_DAYS 설정보다 우선."""
    monkeypatch.setattr(settings, "RETENTION_DAYS", 0)
    tid = str(uuid4())
    asyncio.run(_seed(tid, (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()))

    with TestClient(app) as client:
        r = client.post("/admin/retention/purge", params={"days": 30})
        assert r.status_code == 200, f"관리자 정리 요청 실패: {r.status_code} {r.text}"
        body = r.json()
        # purge_older_than은 전역 삭제라 이전 테스트가 남긴 오래된 레코드도 함께 지워질 수 있음
        # (모듈 스코프 DB 공유) — 최소 1건(방금 심은 100일 경과 레코드)은 반드시 포함돼야 한다.
        assert body["days"] == 30 and body["purged"] >= 1, f"명시 days 미반영: {body}"
