"""Phase 1 Identity 통합 테스트 — GT-loader · GT-register · GT-correlate.

FastAPI TestClient(with 컨텍스트)로 lifespan 포함 기동.
지문 미수집 · 도메인 넘는 주체 통합(op_id) 검증.
"""
import os
import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from arachne.main import app
from arachne.config import settings
from arachne.adapters.store.db import init_db


@pytest.fixture(scope="module", autouse=True)
def setup_identity_db():
    """GT-identity 전용 SQLite DB 초기화."""
    db_path = "test_identity.db"
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)

    settings.DB_URL = f"sqlite:///{db_path}"
    settings.TARGETS = {
        "siteA.example.com": {
            "version": 1,
            "script": "return {title: document.title};",
            "actions": [{"type": "scroll", "args": {"to": "bottom"}}],
        },
        "siteB.example.com": {
            "version": 1,
            "script": "return {title: document.title};",
            "actions": [{"type": "scroll", "args": {"to": "bottom"}}],
        },
    }
    asyncio.run(init_db(settings.DB_URL))

    yield

    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)


def test_gt_loader_registered_op():
    """GT-loader: GET /agent/loader.js?op=<등록 op> → 200 · application/javascript."""
    with TestClient(app) as client:
        # 먼저 op 발급
        resp_op = client.post("/agent/operators", json={"label": "test-loader"})
        assert resp_op.status_code == 200
        op_id = resp_op.json()["op_id"]
        assert op_id.startswith("op_")

        # loader.js 요청
        resp_loader = client.get(f"/agent/loader.js?op={op_id}")
        assert resp_loader.status_code == 200  # GT-loader: 200 확인
        assert "application/javascript" in resp_loader.headers["content-type"]
        assert op_id in resp_loader.text or "op_" in resp_loader.text
        # 로더의 서버 주소는 요청 origin 이어야 한다(하드코딩 localhost:8000 회귀 방지)
        assert "http://testserver" in resp_loader.text
        assert "localhost:8000" not in resp_loader.text


def test_gt_loader_v2_static_and_commands_for_target(monkeypatch):
    """GT-loader: loader.v2.js 는 op 를 본문에 넣지 않고(클라가 src 에서 읽음), commands.js 는 등록 타겟에
    collect 커맨드를 _aaq 로 발행한다(미등록 타겟은 test_calibrate GT-rule)."""
    from arachne.config import settings

    monkeypatch.setattr(settings, "TARGETS", {"127.0.0.1": {
        "version": 1, "script": "return 1;",
        "collect": {"selector": "li a[href*=\"/view/\"]", "fields": ["text", "href"]}}})
    with TestClient(app) as client:
        v2 = client.get("/agent/loader.v2.js?op=op_TEMPLATEPROBE")
        assert v2.status_code == 200 and "application/javascript" in v2.headers["content-type"]
        assert "dispatchCommand" in v2.text and "op_TEMPLATEPROBE" not in v2.text
        cmds = client.get("/agent/commands.js?op=op_x&target=127.0.0.1").text
        assert "window._aaq.push(" in cmds and '"collect"' in cmds and "/view/" in cmds


def test_gt_loader_unregistered_op():
    """GT-loader: 미등록 op도 200(lazy) · application/javascript."""
    with TestClient(app) as client:
        unregistered_op = "op_" + "deadbeef" * 3
        resp = client.get(f"/agent/loader.js?op={unregistered_op}")
        assert resp.status_code == 200  # GT-loader: 미등록도 200
        assert "application/javascript" in resp.headers["content-type"]


def test_gt_register_new_client():
    """GT-register: 신규 op/client 등록 → is_new=True · seen_count=1."""
    with TestClient(app) as client:
        op_id = "op_" + uuid4().hex[:24]
        client_id = "c_" + uuid4().hex[:16] + ".123456789"

        resp = client.post("/agent/register", json={
            "op_id": op_id,
            "client_id": client_id,
            "client_meta": {"ua": "pytest/3.0", "lang": "ko", "tz": "Asia/Seoul"}
        })
        assert resp.status_code == 200  # GT-register: 등록 성공
        data = resp.json()
        assert data["op_id"] == op_id
        assert data["client_id"] == client_id
        assert data["is_new"] is True          # GT-register: 신규 확인
        assert data["seen_count"] == 1         # GT-register: 첫 방문
        assert "first_seen" in data
        assert "last_seen" in data
        assert isinstance(data["personalization"], dict)


def test_gt_register_revisit_seen_count():
    """GT-register: 같은 op/client 재등록 → is_new=False · seen_count 증가."""
    with TestClient(app) as client:
        op_id = "op_" + uuid4().hex[:24]
        client_id = "c_" + uuid4().hex[:16] + ".111111111"

        payload = {
            "op_id": op_id,
            "client_id": client_id,
            "client_meta": {"ua": "pytest/3.0"}
        }

        # 1회
        resp1 = client.post("/agent/register", json=payload)
        assert resp1.status_code == 200
        assert resp1.json()["seen_count"] == 1
        assert resp1.json()["is_new"] is True

        # 2회 (재방문)
        resp2 = client.post("/agent/register", json=payload)
        assert resp2.status_code == 200
        data2 = resp2.json()
        assert data2["is_new"] is False         # GT-register: 재등록 = 기존
        assert data2["seen_count"] == 2         # GT-register: seen_count++ 확인


def test_gt_correlate_two_domains_same_op():
    """GT-correlate: 같은 op_id로 두 target collect → profile이 두 도메인 집계.

    서로 다른 두 target(siteA·siteB)에서 같은 op_id로 수집 후
    GET /agent/profile?op= 가 두 도메인 모두를 한 주체로 집계함을 단언.
    ★ 도메인 넘는 주체 통합 증명.
    """
    with TestClient(app) as client:
        op_id = "op_" + uuid4().hex[:24]
        client_id_a = "c_" + uuid4().hex[:16] + ".222"
        client_id_b = "c_" + uuid4().hex[:16] + ".333"
        task_id_a = str(uuid4())
        task_id_b = str(uuid4())

        # siteA에서 수집 (GT-correlate)
        env_a = {
            "task_id": task_id_a,
            "stage": "action",
            "target": "siteA.example.com",
            "collected_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "payload": {"domain": "siteA"},
            "client_meta": {"url": "https://siteA.example.com", "ua": "pytest-correlate"},
            "op_id": op_id,
            "client_id": client_id_a,
        }
        resp_a = client.put("/api/v1/collect", json=env_a)
        assert resp_a.status_code == 202

        # siteB에서 수집 (GT-correlate) — 같은 op_id, 다른 client_id(도메인별)
        env_b = {
            "task_id": task_id_b,
            "stage": "action",
            "target": "siteB.example.com",
            "collected_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "payload": {"domain": "siteB"},
            "client_meta": {"url": "https://siteB.example.com", "ua": "pytest-correlate"},
            "op_id": op_id,
            "client_id": client_id_b,
        }
        resp_b = client.put("/api/v1/collect", json=env_b)
        assert resp_b.status_code == 202

        # op를 operators에 등록(profile 조회 가능하도록)
        reg_resp = client.post("/agent/register", json={
            "op_id": op_id,
            "client_id": client_id_a,
            "client_meta": {"ua": "pytest-correlate"},
        })
        assert reg_resp.status_code == 200

        # profile 조회 — GT-correlate: 두 도메인 집계 확인
        import time
        time.sleep(0.1)  # 백그라운드 워커 처리 대기

        resp_profile = client.get(f"/agent/profile?op={op_id}")
        assert resp_profile.status_code == 200
        profile = resp_profile.json()
        assert profile["op_id"] == op_id
        domains = profile["domains"]
        assert len(domains) >= 2, f"GT-correlate: 두 도메인 이상이어야 함 (실측={domains})"
        assert "siteA.example.com" in domains
        assert "siteB.example.com" in domains
        assert profile["collection_count"] >= 2


def test_gt_profile_unregistered_op_returns_404():
    """미등록 op에 대한 GET /agent/profile → 404."""
    with TestClient(app) as client:
        resp = client.get("/agent/profile?op=op_does_not_exist_xyz123")
        assert resp.status_code == 404


@pytest.mark.parametrize("bad", ["x');alert(1);//", "<img src=x>", 'a"b', "", "a b"])
def test_register_rejects_unsafe_op_id_GT_register(bad):
    """공개 register 의 op_id 는 관리 UI 에 그려진다 — 따옴표·꺾쇠 등은 저장 전에 거절(XSS 재료 차단)."""
    from fastapi.testclient import TestClient
    from arachne.main import app

    with TestClient(app) as client:
        r = client.post("/agent/register", json={"op_id": bad, "client_id": "c_1"})
        assert r.status_code == 422
