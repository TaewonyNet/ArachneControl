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


@pytest.mark.parametrize("ctype", ["text/html", "image/svg+xml", "application/javascript"])
def test_blob_active_content_served_as_attachment_GT_blob(ctype):
    """공개 업로드가 고른 content-type 으로 스크립트 실행 문서를 내주지 않는다(저장형 XSS 차단)."""
    with TestClient(app) as client:
        op = _new_op(client)
        up = client.post(f"/agent/blob?op={op}", content=b"<script>alert(1)</script>",
                         headers={"content-type": ctype})
        blob_id = up.json()["blob_id"]
        r = client.get(f"/agent/blob/{blob_id}?op={op}")
        assert r.status_code == 200
        assert r.headers["content-type"] == "application/octet-stream"
        assert r.headers["content-disposition"].startswith("attachment")
        assert r.headers["x-content-type-options"] == "nosniff"
        assert "sandbox" in r.headers["content-security-policy"]


def test_blob_raster_image_served_inline_sandboxed_GT_blob():
    with TestClient(app) as client:
        op = _new_op(client)
        up = client.post(f"/agent/blob?op={op}", content=b"\x89PNG\r\n\x1a\n",
                         headers={"content-type": "image/png"})
        r = client.get(f"/agent/blob/{up.json()['blob_id']}?op={op}")
        assert r.headers["content-type"] == "image/png"
        assert "content-disposition" not in r.headers
        assert "sandbox" in r.headers["content-security-policy"]


def test_blob_chunk_upload_reports_size_GT_blob():
    """GT-blob: 청크(GET 비콘) 경로도 단일 업로드처럼 결과에 size(조립된 바이트 수)를 준다."""
    import base64
    with TestClient(app) as client:
        op = _new_op(client)
        payload = b"\x89PNG\r\n" + b"x" * 40
        b64 = base64.b64encode(payload).decode()
        parts = [b64[:20], b64[20:]]
        for i, part in enumerate(parts):
            r = client.get("/api/v1/blob-chunk.json", params={
                "op": op, "upload_id": "u_size_1", "idx": i, "total": len(parts),
                "content_type": "image/png", "data": part})
            assert r.status_code == 202
        v = client.get(f"/agent/session?op={op}").json()["last_result"]["verify"]
        assert v["ok"] is True and v["content_type"] == "image/png"
        assert v["size"] == len(payload)
