"""v2-C 통합 테스트 — GT-siteid · GT-sync (specs/16 §5·§7).

site_id = 불투명 안정 인덱스(D-siteid): 호스트네임은 가변 라벨/별칭, 키는 site_id.
동기화 = 서버 정본 date-delta pull(JSONP, CORS-free).
"""
import asyncio
import os
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from arachne.adapters.store.db import init_db
from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository
from arachne.config import settings
from arachne.domain.schemas import ClientMeta, CollectionEnvelope
from arachne.main import app


@pytest.fixture(scope="module", autouse=True)
def setup_siteid_db():
    """v2-C 전용 SQLite DB 초기화."""
    db_path = "test_siteid_sync.db"
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)
    settings.DB_URL = f"sqlite:///{db_path}"
    asyncio.run(init_db(settings.DB_URL))
    yield
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)


def _repo() -> SqliteCollectionRepository:
    return SqliteCollectionRepository(settings.DB_URL)


def _envelope(target: str, op: str, collected_at: datetime, payload: dict) -> CollectionEnvelope:
    return CollectionEnvelope(
        task_id=f"t_{target}_{collected_at.timestamp()}",
        stage="script",
        target=target,
        collected_at=collected_at,
        payload=payload,
        client_meta=ClientMeta(url=f"https://{target}/", ua="UA"),
        op_id=op,
        client_id="c_v2c",
    )


# --- GT-siteid ---------------------------------------------------------

@pytest.mark.asyncio
async def test_resolve_site_auto_maps_GT_siteid():
    """GT-siteid: 첫 호스트네임 등장 시 site_id 자동 생성·매핑, 멱등."""
    repo = _repo()
    sid1 = await repo.resolve_site("auto-a.example.com")
    sid1b = await repo.resolve_site("auto-a.example.com")
    sid2 = await repo.resolve_site("auto-b.example.com")
    assert sid1 and sid1.startswith("s_"), "불투명 site_id 미생성"
    assert sid1 == sid1b, "같은 호스트네임은 같은 site_id(멱등) 여야"
    assert sid1 != sid2, "다른 호스트네임은 다른 site_id"


@pytest.mark.asyncio
async def test_collection_site_id_invariant_on_rename_GT_siteid():
    """GT-siteid: name(라벨) 변경 후에도 collections·site_hosts의 site_id 불변."""
    repo = _repo()
    op = "op_siteid_rename"
    await repo.upsert(
        _envelope("rename.example.com", op, datetime.now(timezone.utc), {"k": 1}),
        status="stored",
    )
    sid_before = await repo.resolve_site("rename.example.com", auto=False)
    assert sid_before is not None

    # 적재된 수집의 site_id 확인(델타로 조회)
    delta = await repo.sync_delta(op)
    assert delta and delta[0]["site_id"] == sid_before

    # 라벨 변경 — site_id 는 surrogate라 불변이어야
    await repo.rename_site(sid_before, "새 사이트 이름")
    site = await repo.get_site(sid_before)
    assert site is not None and site["name"] == "새 사이트 이름", "라벨 변경 실패"

    sid_after = await repo.resolve_site("rename.example.com", auto=False)
    delta_after = await repo.sync_delta(op)
    assert sid_after == sid_before, "라벨 변경이 site_id를 바꿈 — surrogate 위반"
    assert delta_after[0]["site_id"] == sid_before, "과거 collections의 site_id가 바뀜"


@pytest.mark.asyncio
async def test_resolve_site_no_duplicate_GT_siteid():
    """GT-siteid: 동일 호스트 반복 해석이 단일 site_id로 수렴(OR IGNORE 경쟁 안전)."""
    repo = _repo()
    ids = set()
    for _ in range(5):
        ids.add(await repo.resolve_site("dup.example.com"))
    assert len(ids) == 1, "동일 호스트가 여러 site_id로 분기됨(경쟁/중복)"


@pytest.mark.asyncio
async def test_host_alias_maps_same_site_GT_siteid():
    """GT-siteid: 수동 별칭으로 다른 호스트네임을 같은 site_id에 N:1 매핑."""
    repo = _repo()
    primary = await repo.resolve_site("alias-primary.example.com")
    await repo.add_host_alias("alias-mobile.example.com", primary)
    mapped = await repo.resolve_site("alias-mobile.example.com", auto=False)
    assert mapped == primary, "별칭이 같은 site_id로 해석되지 않음"


# --- GT-sync -----------------------------------------------------------

@pytest.mark.asyncio
async def test_sync_delta_since_cursor_GT_sync():
    """GT-sync: since(cursor=서버 수신 시각) 이후 델타만 반환(date-delta, 서버 정본)."""
    repo = _repo()
    op = "op_sync_delta"
    # 클라 시각은 task_id 구분용으로만 다르게(커서는 서버 received_at 기준)
    t1 = datetime(2020, 1, 1, tzinfo=timezone.utc)
    t2 = datetime(2020, 1, 2, tzinfo=timezone.utc)
    await repo.upsert(_envelope("sync.example.com", op, t1, {"n": 1}), status="stored")
    d1 = await repo.sync_delta(op)
    assert len(d1) == 1
    cursor = d1[0]["received_at"]  # 서버 수신 시각 = 권위 커서

    await asyncio.sleep(0.01)
    await repo.upsert(_envelope("sync.example.com", op, t2, {"n": 2}), status="stored")

    both = await repo.sync_delta(op, since=None)
    assert len(both) == 2, "cursor 없으면 전체"

    after = await repo.sync_delta(op, since=cursor)
    assert len(after) == 1, "cursor 이후 델타는 1건이어야(cursor 자신 제외)"
    assert after[0]["payload"] == {"n": 2}


@pytest.mark.asyncio
async def test_received_at_is_server_time_GT_sync():
    """GT-sync: received_at=서버 수신 시각(클라 조작 불가)·insert 1회 고정,
    received→stored 전이에 보존, processed_at만 갱신(시간 의미 분리)."""
    repo = _repo()
    op = "op_time_sem"
    client_t = datetime(2020, 5, 1, tzinfo=timezone.utc)
    env = _envelope("time.example.com", op, client_t, {"k": 1})

    await repo.upsert(env, status="received")  # write-ahead
    r1 = (await repo.get(env.task_id))[0]
    assert r1.status == "received"
    assert r1.collected_at == client_t, "클라 수집 시각이 보존돼야"
    assert r1.received_at > client_t, "received_at은 서버 현재 시각이어야(클라 시각 아님)"
    assert r1.processed_at is None, "아직 저장 전(received)인데 processed_at 이 찍힘"
    recv_first = r1.received_at

    await asyncio.sleep(0.01)
    await repo.upsert(env, status="stored")    # worker 전이
    r2 = (await repo.get(env.task_id))[0]
    assert r2.status == "stored"
    assert r2.received_at == recv_first, "received_at은 전이 시 보존(덮어쓰기 금지)"
    assert r2.processed_at is not None and r2.processed_at >= r2.received_at


def test_sync_jsonp_endpoint_GT_sync():
    """GT-sync: /api/v1/sync.js → JSONP 래핑 + 콜백명 화이트리스트(주입 차단)."""
    with TestClient(app) as client:
        op = "op_sync_jsonp"
        # 데이터 1건 적재(PUT collect)
        env = _envelope("jsonp.example.com", op, datetime.now(timezone.utc), {"x": 9})
        r_put = client.put("/api/v1/collect", json={
            "task_id": str(env.task_id), "stage": env.stage, "target": env.target,
            "collected_at": env.collected_at.isoformat(),
            "payload": env.payload,
            "client_meta": env.client_meta.model_dump(),
            "op_id": env.op_id, "client_id": env.client_id, "sig": None,
        })
        assert r_put.status_code == 202

        # 정상 콜백명
        r = client.get(f"/api/v1/sync.js?op={op}&target=jsonp.example.com&cb=myCb")
        assert r.status_code == 200
        assert "application/javascript" in r.headers["content-type"]
        assert r.text.startswith("myCb("), "JSONP 콜백 래핑 안 됨"
        assert '"count": 1' in r.text or '"count":1' in r.text

        # 악의적 콜백명 → 기본값으로 격하(JS 주입 차단)
        r_bad = client.get(f"/api/v1/sync.js?op={op}&target=jsonp.example.com&cb=alert(1)//")
        assert r_bad.status_code == 200
        assert r_bad.text.startswith("arachneSync("), "콜백명 새니타이즈 실패"


def _put(client, env) -> None:
    r = client.put("/api/v1/collect", json={
        "task_id": str(env.task_id), "stage": env.stage, "target": env.target,
        "collected_at": env.collected_at.isoformat(), "payload": env.payload,
        "client_meta": env.client_meta.model_dump(), "op_id": env.op_id, "client_id": env.client_id,
    })
    assert r.status_code == 202


def test_sync_jsonp_scoped_to_requesting_site_GT_sync():
    """GT-sync: sync.js 는 요청한 페이지의 사이트(별칭 포함) 데이터만 준다 — 로더가 그 페이지의
    localStorage 에 쌓으므로, 다른 사이트에서 모은 데이터가 이 사이트에 넘어가면 안 된다."""
    with TestClient(app) as client:
        op = "op_sync_scope"
        _put(client, _envelope("scope-a.example.com", op, datetime.now(timezone.utc), {"site": "a"}))
        _put(client, _envelope("scope-b.example.com", op, datetime.now(timezone.utc), {"site": "b"}))

        a = client.get(f"/api/v1/sync.js?op={op}&target=scope-a.example.com&cb=cb").text
        assert '"site": "a"' in a and '"site": "b"' not in a

        unknown = client.get(f"/api/v1/sync.js?op={op}&target=never-seen.example.com&cb=cb").text
        assert '"count": 0' in unknown

        assert client.get(f"/api/v1/sync.js?op={op}&cb=cb").status_code == 422  # target 필수

