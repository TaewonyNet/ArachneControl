"""GT-frame-*: frame_extract 서버측 검증 (specs/22 §6·§7).

- 서버 same-origin 심층 방어: op의 최근 client_meta.url origin과 다른 url은 422(클라 우회 대비).
- 레시피 편입: frame_extract 단계를 포함한 레시피 저장→재로딩 무결.
"""
import asyncio
import os

import pytest
from fastapi.testclient import TestClient

from arachne.adapters.store.db import init_db
from arachne.config import settings
from arachne.main import app


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    db_path = "test_frame_extract.db"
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


def test_frame_extract_server_cross_origin_422_GT_frame_cross_origin_block():
    """GT-frame-cross-origin-block: 서버가 op의 최근 client_meta.url origin과 다른 frame_extract url을 422로 거부(심층 방어)."""
    from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository
    from arachne.domain.schemas import ClientMeta, CollectionEnvelope

    with TestClient(app) as client:
        op = client.post("/agent/operators", json={"label": "fe-x"}).json()["op_id"]
        # op의 최근 페이지 origin 확립(수집 봉투 client_meta.url = https://ex.com/list)
        repo = SqliteCollectionRepository(settings.DB_URL)
        env = CollectionEnvelope(
            task_id="t_fe_x", stage="script", target="ex.com",
            collected_at="2026-07-12T00:00:00+00:00", payload={"k": 1},
            client_meta=ClientMeta(url="https://ex.com/list", ua="t"),
            op_id=op, client_id="c")
        asyncio.run(repo.upsert(env, status="stored"))

        # cross-origin(evil.com) → 422 (서버 심층 방어)
        r = client.post(f"/agent/action?op={op}", json={
            "action": "frame_extract", "url": "https://evil.com/x",
            "selector": ".h", "fields": ["text"]})
        assert r.status_code == 422, f"cross-origin frame_extract는 422여야. 실측={r.status_code}"

        # same-origin(ex.com) → 200 queued
        r2 = client.post(f"/agent/action?op={op}", json={
            "action": "frame_extract", "url": "https://ex.com/detail/1",
            "selector": ".h", "fields": ["text"]})
        assert r2.status_code == 200, f"same-origin frame_extract는 통과해야. 실측={r2.status_code}"
        assert r2.json()["queued"] is True and r2.json()["action"] == "frame_extract"


def test_frame_extract_unknown_origin_passthrough_GT_frame_cross_origin_block():
    """GT-frame-cross-origin-block: op의 최근 url을 모르면(수집 이력 없음) 서버는 통과(클라 검증에 위임)."""
    with TestClient(app) as client:
        op = client.post("/agent/operators", json={"label": "fe-unknown"}).json()["op_id"]
        # 수집 이력 없는 op → last_client_url None → 서버는 origin 판단 불가, 통과
        r = client.post(f"/agent/action?op={op}", json={
            "action": "frame_extract", "url": "https://whatever.com/x",
            "selector": ".h", "fields": ["text"]})
        assert r.status_code == 200, f"origin 미상 op는 통과해야(클라 검증 위임). 실측={r.status_code}"
        assert r.json()["action"] == "frame_extract"


def test_frame_extract_in_recipe_roundtrip_GT_frame_recipe():
    """GT-frame-recipe: frame_extract를 포함한 레시피 저장 → 재로딩 시 단계 무결 보존."""
    with TestClient(app) as client:
        op = client.post("/agent/operators", json={"label": "fe-r"}).json()["op_id"]
        steps = [
            {"action": "frame_extract", "url": "https://ex.com/detail/1",
             "selector": ".item", "fields": ["text", "href"], "wait_ms": 5000},
        ]
        saved = client.post(f"/agent/recipes?op={op}", json={
            "host": "ex.com", "name": "frame-rcp", "steps": steps, "extract": None}).json()

        got = client.get(f"/agent/recipes/{saved['recipe_id']}").json()
        assert got["steps"] == steps, f"frame_extract 단계가 보존돼야. 실측={got.get('steps')}"
        fe = got["steps"][0]
        assert fe["action"] == "frame_extract" and fe["url"] == "https://ex.com/detail/1"
        assert fe["selector"] == ".item" and fe["wait_ms"] == 5000
