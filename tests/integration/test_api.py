import pytest
import os
import json
import httpx
from datetime import datetime, timezone
from uuid import uuid4

from arachne.main import app
from arachne.config import settings
from arachne.adapters.store.db import init_db

@pytest.fixture(scope="module")
def test_setup():
    if os.path.exists("test_api.db"):
        os.remove("test_api.db")
    if os.path.exists("test_api.db-wal"):
        os.remove("test_api.db-wal")
    if os.path.exists("test_api.db-shm"):
        os.remove("test_api.db-shm")
        
    settings.DB_URL = "sqlite:///test_api.db"
    
    settings.TARGETS = {
        "example.com": {
            "version": 1,
            "script": "return {title: document.title};",
            "actions": [{"type": "scroll", "args": {"to": "bottom"}}]
        }
    }
    
    import asyncio
    asyncio.run(init_db(settings.DB_URL))
    
    yield
    
    if os.path.exists("test_api.db"):
        os.remove("test_api.db")
    if os.path.exists("test_api.db-wal"):
        os.remove("test_api.db-wal")
    if os.path.exists("test_api.db-shm"):
        os.remove("test_api.db-shm")

@pytest.mark.asyncio
async def test_health_endpoint(test_setup):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

@pytest.mark.asyncio
async def test_command_api_registered_target(test_setup):
    """GT-1: 등록 타겟 → payload 발행(task_id·script·actions·collect_endpoint)."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/agent/payload?target=example.com")
        assert response.status_code == 200
        data = response.json()
        assert "task_id" in data
        assert data["target"] == "example.com"
        assert data["version"] == 1
        assert "return {title: document.title};" in data["script"]
        assert data["actions"] == [{"type": "scroll", "args": {"to": "bottom"}}]
        assert data["collect_endpoint"] == "/api/v1/collect"
        assert data["ttl_seconds"] == 300
        # sig 필드 제거(D-hmac-drop) — 페이로드에 더 이상 노출되지 않아야 한다
        assert "sig" not in data

@pytest.mark.asyncio
async def test_command_api_unregistered_target(test_setup):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/agent/payload?target=unregistered.com")
        assert response.status_code == 404

@pytest.mark.asyncio
async def test_command_api_missing_target(test_setup):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/agent/payload")
        assert response.status_code == 422

@pytest.mark.asyncio
async def test_command_api_csp_js_fallback(test_setup):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/agent/payload.js?target=example.com")
        assert response.status_code == 200
        assert "application/javascript" in response.headers["content-type"]
        assert "_aaq.push" in response.text

@pytest.mark.asyncio
async def test_collection_flow_and_query(test_setup):
    """GT-loss: write-ahead(received) 적재 → 무손실 확인. PUT 후 DB에 레코드 보장."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        task_id = str(uuid4())
        envelope_action = {
            "task_id": task_id,
            "stage": "action",
            "target": "example.com",
            "collected_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "payload": {"scraped_items": 10},
            "client_meta": {"url": "https://example.com", "ua": "pytest"},
            "op_id": "op_test_gt_loss",
            "client_id": "c_test_gt_loss"
        }
        response1 = await client.put("/api/v1/collect", json=envelope_action)
        assert response1.status_code == 202
        data1 = response1.json()
        assert data1["task_id"] == task_id
        assert data1["stage"] == "action"
        assert data1["status"] == "queued"

        import asyncio
        await asyncio.sleep(0.1)

        response_get = await client.get(f"/api/v1/collect/{task_id}")
        assert response_get.status_code == 200
        get_data = response_get.json()
        assert get_data["task_id"] == task_id
        assert len(get_data["stages"]) == 1
        assert get_data["stages"][0]["stage"] == "action"
        assert get_data["stages"][0]["payload"] == {"scraped_items": 10}

@pytest.mark.asyncio
async def test_collection_fallback_get_beacon(test_setup):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        task_id = str(uuid4())
        payload_data = {"scraped_items": 20}
        client_meta = {"url": "https://example.com", "ua": "pytest"}
        collected_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        
        beacon_payload = {
            "task_id": task_id,
            "stage": "script",
            "target": "example.com",
            "collected_at": collected_at,
            "payload": payload_data,
            "client_meta": client_meta,
            "op_id": "op_test_beacon",
            "client_id": "c_test_beacon"
        }
        
        encoded_envelope = json.dumps(beacon_payload)
        response = await client.get(f"/api/v1/collect.json?envelope={encoded_envelope}")
        assert response.status_code == 202

        import asyncio
        await asyncio.sleep(0.1)

        response_get = await client.get(f"/api/v1/collect/{task_id}")
        assert response_get.status_code == 200
        get_data = response_get.json()
        assert get_data["task_id"] == task_id
        assert len(get_data["stages"]) == 1
        assert get_data["stages"][0]["stage"] == "script"
        assert get_data["stages"][0]["payload"] == {"scraped_items": 20}

@pytest.mark.asyncio
async def test_status_endpoint(test_setup):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/status")
        assert response.status_code == 200
        data = response.json()
        assert "published" in data
        assert "received" in data
        assert "stored" in data
        assert "errors" in data
        assert "version" in data


@pytest.mark.asyncio
async def test_collection_two_stage_GT3(test_setup):
    """GT-3: action·script 2단계 수집 → 조회 시 stage별 payload 일치."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        tid = str(uuid4())
        base = {
            "task_id": tid, "target": "example.com",
            "collected_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "client_meta": {"url": "https://example.com", "ua": "pytest"},
            "op_id": "op_gt3", "client_id": "c_gt3",
        }
        r1 = await client.put("/api/v1/collect", json={**base, "stage": "action", "payload": {"a": 1}})
        r2 = await client.put("/api/v1/collect", json={**base, "stage": "script", "payload": {"s": 2}})
        assert r1.status_code == 202 and r2.status_code == 202
        rg = await client.get(f"/api/v1/collect/{tid}")
        assert rg.status_code == 200
        stages = {s["stage"]: s["payload"] for s in rg.json()["stages"]}
        assert stages["action"] == {"a": 1}
        assert stages["script"] == {"s": 2}
