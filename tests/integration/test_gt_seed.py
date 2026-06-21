"""GT-seed: lifespan 워커 기동 → PUT 수집 → 폴링 → status == "stored" 단언.

FastAPI TestClient를 with 컨텍스트로 사용해 lifespan(백그라운드 워커)을 함께 기동한다.
"""
import os
import time
import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from arachne.main import app
from arachne.config import settings
from arachne.adapters.store.db import init_db


@pytest.fixture(scope="module", autouse=True)
def setup_gt_seed_db():
    """GT-seed 전용 in-process SQLite DB 초기화."""
    db_path = "test_gt_seed.db"
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)

    settings.DB_URL = f"sqlite:///{db_path}"
    settings.TARGETS = {
        "seed.example.com": {
            "version": 1,
            "script": "return {title: document.title};",
            "actions": [{"type": "click", "args": {"selector": "body"}}],
        }
    }

    # init_db는 비동기 → 동기 브리지
    asyncio.run(init_db(settings.DB_URL))

    yield

    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)


def test_gt_seed_collect_stored():
    """GT-seed: lifespan 워커와 함께 PUT /api/v1/collect 후 GET에서 status == 'stored' 확인."""
    task_id = str(uuid4())
    envelope_payload = {
        "task_id": task_id,
        "stage": "action",
        "target": "seed.example.com",
        "collected_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "payload": {"items": 3},
        "client_meta": {"url": "https://seed.example.com", "ua": "pytest-gt-seed"},
        "op_id": "op_test_seed",
        "client_id": "c_test_seed",
    }

    # with 컨텍스트 = lifespan(startup/shutdown) 포함 기동
    with TestClient(app) as client:
        # PUT 수집
        resp_put = client.put("/api/v1/collect", json=envelope_payload)
        assert resp_put.status_code == 202
        assert resp_put.json()["task_id"] == task_id
        assert resp_put.json()["status"] == "queued"

        # 백그라운드 워커가 consume → upsert(stored) 할 때까지 폴링 (최대 3초)
        stored = False
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            resp_get = client.get(f"/api/v1/collect/{task_id}")
            if resp_get.status_code == 200:
                stages = resp_get.json().get("stages", [])
                if stages and stages[0].get("status") == "stored":
                    stored = True
                    break
            time.sleep(0.05)

        assert stored, f"GT-seed: status가 'stored'로 전환되지 않았습니다. task_id={task_id}"

        # 최종 GET 재확인
        resp_final = client.get(f"/api/v1/collect/{task_id}")
        assert resp_final.status_code == 200
        data = resp_final.json()
        assert data["task_id"] == task_id
        assert len(data["stages"]) == 1
        assert data["stages"][0]["status"] == "stored"
        assert data["stages"][0]["payload"] == {"items": 3}
