"""블롭 업로드·조회 통합 테스트 (specs/17 §2 `fetch_image`) — GT-blob.

로더가 fetch_image로 받은 바이너리를 POST /agent/blob으로 업로드 → 서버가 op-스코프
블롭 스토어에 보관 → 운영자/브리지가 GET /agent/blob/{id}로 내려받는 왕복을 검증한다.
"""
import os

from fastapi.testclient import TestClient

import pytest

from arachne.adapters.store.db import init_db
from arachne.config import settings
from arachne.main import app

import asyncio


@pytest.fixture(scope="module", autouse=True)
def setup_blob_db():
    db_path = "test_blob.db"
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


def _new_op(client: TestClient) -> str:
    return client.post("/agent/operators", json={"label": "blob"}).json()["op_id"]


def test_blob_upload_download_roundtrip_GT_blob():
    """GT-blob: 업로드한 바이트·content-type이 조회 시 그대로 나온다 + session.last_result 갱신."""
    with TestClient(app) as client:
        op = _new_op(client)
        payload = b"\xff\xd8\xff\xe0fake-jpeg-bytes"

        up = client.post(f"/agent/blob?op={op}", content=payload,
                         headers={"Content-Type": "image/jpeg"})
        assert up.status_code == 200
        blob_id = up.json()["blob_id"]
        assert blob_id.startswith("blob_")

        s = client.get(f"/agent/session?op={op}").json()
        assert s["last_result"]["action"] == "fetch_image"
        assert s["last_result"]["verify"]["ok"] is True
        assert s["last_result"]["verify"]["blob_id"] == blob_id
        assert s["last_result"]["verify"]["size"] == len(payload)

        down = client.get(f"/agent/blob/{blob_id}?op={op}")
        assert down.status_code == 200
        assert down.content == payload
        assert down.headers["content-type"] == "image/jpeg"


def test_blob_wrong_op_rejected_GT_blob():
    """GT-blob: 다른 op으로는 blob_id를 알아도 못 가져간다(op-스코프)."""
    with TestClient(app) as client:
        op_a = _new_op(client)
        op_b = _new_op(client)
        up = client.post(f"/agent/blob?op={op_a}", content=b"abc",
                         headers={"Content-Type": "text/plain"})
        blob_id = up.json()["blob_id"]

        down = client.get(f"/agent/blob/{blob_id}?op={op_b}")
        assert down.status_code == 404


def test_blob_missing_id_404_GT_blob():
    """GT-blob: 존재하지 않는 blob_id는 404."""
    with TestClient(app) as client:
        op = _new_op(client)
        down = client.get(f"/agent/blob/blob_nonexistent?op={op}")
        assert down.status_code == 404


def test_blob_size_limit_rejected_GT_blob():
    """GT-blob: MAX_BLOB_BYTES 초과 업로드는 413."""
    from arachne.adapters.blob_store import MAX_BLOB_BYTES

    with TestClient(app) as client:
        op = _new_op(client)
        oversized = b"x" * (MAX_BLOB_BYTES + 1)
        up = client.post(f"/agent/blob?op={op}", content=oversized,
                         headers={"Content-Type": "application/octet-stream"})
        assert up.status_code == 413
