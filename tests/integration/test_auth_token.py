"""GT-auth-token / GT-no-hmac — P1 보안: Jupyter식 토큰 인증(기본 ON) + 死코드 제거.

specs/08 §5(D-auth-token)·§6(D-hmac-drop).
- 인증은 secure-by-default: ADMIN_TOKEN 미설정이어도 자동 생성 토큰으로 ON. 무인증은
  ARACHNE_DISABLE_AUTH로만 명시적 opt-out.
- HMAC_SECRET·sig 필드(선언만·검증 0)는 제거.
"""
from __future__ import annotations

import asyncio
import os

import pytest
from fastapi.testclient import TestClient

from arachne.adapters.store.db import init_db
from arachne.api.deps import effective_admin_token  # 미구현 시 ImportError → RED
from arachne.config import settings
from arachne.main import app

ADMIN_EP = "/agent/operators"  # GET — require_admin 보호 라우트


@pytest.fixture(scope="module", autouse=True)
def _db():
    db = "test_authtoken.db"
    for s in ("", "-wal", "-shm"):
        if os.path.exists(db + s):
            os.remove(db + s)
    settings.DB_URL = f"sqlite:///{db}"
    settings.TARGETS = {}
    asyncio.run(init_db(settings.DB_URL))
    yield
    for s in ("", "-wal", "-shm"):
        if os.path.exists(db + s):
            os.remove(db + s)


@pytest.fixture
def _reset_auth():
    prev_t = settings.ADMIN_TOKEN
    prev_d = settings.DISABLE_AUTH
    yield
    settings.ADMIN_TOKEN = prev_t
    settings.DISABLE_AUTH = prev_d


def test_auth_on_by_default_GT_auth_token(_reset_auth):
    """GT-auth-token: 토큰 미설정이어도 인증 ON(자동 생성) — 무토큰 401, 생성 토큰 200."""
    settings.ADMIN_TOKEN = ""
    settings.DISABLE_AUTH = False
    tok = effective_admin_token()
    assert tok, "기본은 자동 생성 토큰(fail-open 아님)이어야"
    with TestClient(app) as c:
        assert c.get(ADMIN_EP).status_code == 401, "무토큰인데 통과(fail-open)"
        assert c.get(ADMIN_EP, headers={"X-Admin-Token": tok}).status_code == 200


def test_explicit_token_GT_auth_token(_reset_auth):
    """GT-auth-token: ADMIN_TOKEN 설정 시 그 값이 effective — 일치 200, 불일치/누락 401."""
    settings.ADMIN_TOKEN = "fixed-xyz"
    settings.DISABLE_AUTH = False
    assert effective_admin_token() == "fixed-xyz"
    with TestClient(app) as c:
        assert c.get(ADMIN_EP, headers={"X-Admin-Token": "fixed-xyz"}).status_code == 200
        assert c.get(ADMIN_EP, headers={"X-Admin-Token": "wrong"}).status_code == 401
        assert c.get(ADMIN_EP).status_code == 401


def test_disable_auth_GT_auth_token(_reset_auth):
    """GT-auth-token: ARACHNE_DISABLE_AUTH=1(=settings.DISABLE_AUTH) 명시 opt-out 시 무인증."""
    settings.ADMIN_TOKEN = ""
    settings.DISABLE_AUTH = True
    assert effective_admin_token() is None, "비활성 시 effective는 None(인증 끔)"
    with TestClient(app) as c:
        assert c.get(ADMIN_EP).status_code == 200, "DISABLE_AUTH인데 차단됨"


def test_no_dead_hmac_GT_no_hmac():
    """GT-no-hmac: HMAC_SECRET·sig(검증 없는 死코드) 제거 — 스키마/설정에서 사라져야."""
    from arachne.config import Settings
    from arachne.domain.schemas import CollectionEnvelope, CollectionRecord, TaskPayload

    assert "sig" not in CollectionEnvelope.model_fields, "CollectionEnvelope.sig 잔존"
    assert "sig" not in TaskPayload.model_fields, "TaskPayload.sig 잔존"
    assert "sig" not in CollectionRecord.model_fields, "CollectionRecord.sig 잔존"
    assert "HMAC_SECRET" not in Settings.model_fields, "Settings.HMAC_SECRET 잔존"
    # 직렬화 출력에도 sig가 없어야 한다 — model_serializer 등으로 死필드를 부활시키지 말 것
    tp = TaskPayload(task_id="t", target="ex.com", version=1, script="x",
                     actions=[], collect_endpoint="/api/v1/collect", ttl_seconds=300)
    assert "sig" not in tp.model_dump(), "TaskPayload 직렬화에 sig 부활(serializer 금지)"
    assert "sig" not in tp.model_dump_json(), "TaskPayload JSON에 sig 부활"
