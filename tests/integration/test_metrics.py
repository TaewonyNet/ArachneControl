# -*- coding: utf-8 -*-
"""GT-metrics: `/metrics`(Prometheus exposition) — `/status`와 동일 카운터를 텍스트로 노출."""
import asyncio
import os
import time
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from arachne.adapters.store.db import init_db
from arachne.config import settings
from arachne.main import app


@pytest.fixture(scope="module", autouse=True)
def setup_db():
    db_path = "test_metrics.db"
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


def test_metrics_exposes_counters_and_reflects_collect_GT_metrics():
    """GT-metrics: 카운터 6종+build_info 노출, PUT collect 후 received_total이 증가."""
    with TestClient(app) as client:
        r0 = client.get("/metrics")
        assert r0.status_code == 200
        assert r0.headers["content-type"].startswith("text/plain")
        for metric in (
            "arachne_published_total", "arachne_received_total", "arachne_stored_total",
            "arachne_errors_total", "arachne_queue_dropped_total", "arachne_rate_limited_total",
            "arachne_build_info",
        ):
            assert metric in r0.text, f"메트릭 누락: {metric}"

        before = int([ln for ln in r0.text.splitlines() if ln.startswith("arachne_received_total")][0].split()[-1])

        task_id = str(uuid4())
        env = {
            "task_id": task_id, "stage": "action", "target": "example.com",
            "collected_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "payload": {"n": 1}, "client_meta": {"url": "https://example.com", "ua": "t"},
            "op_id": "op_metrics", "client_id": "c_metrics",
        }
        pr = client.put("/api/v1/collect", json=env)
        assert pr.status_code == 202

        r1 = client.get("/metrics")
        # worker가 큐를 소비해 별도 스레드에서 upsert를 마치도록 잠시 대기한 뒤 종료해야
        # TestClient __exit__(lifespan shutdown)이 in-flight 스레드와 경합하지 않는다.
        time.sleep(0.2)
        after = int([ln for ln in r1.text.splitlines() if ln.startswith("arachne_received_total")][0].split()[-1])
        assert after == before + 1, f"received_total이 collect 후 증가하지 않음: {before} -> {after}"
