"""백엔드 하드닝 — GT-hardening: 페이로드 한도·예외 비누출·DB 인덱스."""
import asyncio
import os
import sqlite3
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from arachne.adapters.store.db import init_db
from arachne.config import settings
from arachne.main import app


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    db_path = "test_hardening.db"
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)
    settings.DB_URL = f"sqlite:///{db_path}"
    settings.TARGETS = {}
    asyncio.run(init_db(settings.DB_URL))
    yield db_path
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)


def test_collect_payload_limit_GT_hardening():
    """GT-hardening: 과대 페이로드(PUT 본문)는 413(DoS 방지)."""
    with TestClient(app) as client:
        big_items = [{"field": "text", "value": "x" * 1000} for _ in range(300)]  # ~300KB
        r = client.put("/api/v1/collect", json={
            "task_id": "t_big", "stage": "script", "target": "ex.com",
            "collected_at": "2026-06-07T00:00:00+00:00", "payload": {"items": big_items},
            "client_meta": {"url": "https://ex.com/", "ua": "t"},
            "op_id": "op_x", "client_id": "c", "sig": None})
        assert r.status_code == 413


def test_collect_beacon_bad_envelope_no_leak_GT_hardening():
    """GT-hardening: 잘못된 봉투는 422 + 내부 예외 문자열 비노출."""
    with TestClient(app) as client:
        r = client.get("/api/v1/collect.json?envelope=" + quote("{not json"))
        assert r.status_code == 422
        assert "Traceback" not in r.text and "Error(" not in r.text
        assert "올바르지 않" in r.json()["detail"]


def test_reprocess_recovers_received_GT_hardening():
    """GT-hardening: 'received'에 멈춘 수집을 /admin/reprocess가 'stored'로 복구.

    NOTE: 기동 시 자동 복구(main.lifespan reprocess_received)가 있으므로, 수동
    엔드포인트 자체를 검증하려면 기동(TestClient 진입) **이후**에 멈춘 레코드를
    시드해야 한다(기동 복구가 먼저 먹어버리지 않도록).
    """
    import asyncio as _a

    from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository
    from arachne.domain.schemas import ClientMeta, CollectionEnvelope

    repo = SqliteCollectionRepository(settings.DB_URL)
    env = CollectionEnvelope(
        task_id="t_stuck", stage="script", target="ex.com",
        collected_at="2026-06-07T00:00:00+00:00", payload={"k": 1},
        client_meta=ClientMeta(url="https://ex.com/", ua="t"),
        op_id="op_re", client_id="c",
    )
    with TestClient(app) as client:
        # 기동 자동 복구가 끝난 뒤 멈춘 상태를 모사(워커 못 간 received) → 수동 복구 검증.
        _a.run(repo.upsert(env, status="received"))
        r = client.post("/admin/reprocess").json()
        assert r["reprocessed"] >= 1
        rows = client.get("/api/v1/collections?op=op_re").json()["collections"]
        assert any(x["task_id"] == "t_stuck" and x["status"] == "stored" for x in rows)


def test_trials_retention_GT_hardening():
    """GT-hardening: 교정 히스토리(trials)는 op당 최근 N건만 보존(무한 적재 방지)."""
    import asyncio as _a

    from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository

    repo = SqliteCollectionRepository(settings.DB_URL)

    async def _fill():
        for i in range(60):
            await repo.add_trial("op_tr", "ex.com", f".s{i}", {"items": [i]})
        return await repo.list_trials("op_tr", limit=1000)

    rows = _a.run(_fill())
    assert len(rows) <= 50, f"trials 보존 상한 초과: {len(rows)}"


def test_db_indexes_created_GT_hardening(setup_db):
    """GT-hardening: 조회 인덱스가 생성됐는지(풀스캔 방지)."""
    conn = sqlite3.connect(setup_db)
    try:
        names = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
    finally:
        conn.close()
    assert "idx_collections_op" in names
    assert "idx_collections_received" in names
