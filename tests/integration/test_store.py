"""SQLite 저장소 — 실제 DB 파일(임시 디렉터리)로 upsert·조회·통계·덮어쓰기 규칙을 본다(medium)."""
from datetime import datetime, timezone
from uuid import uuid4

import pytest

from arachne.adapters.store.db import init_db
from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository
from arachne.domain.schemas import ClientMeta, CollectionEnvelope


def _env(task_id: str, op_id: str, payload: dict, stage: str = "action") -> CollectionEnvelope:
    return CollectionEnvelope(
        task_id=task_id, stage=stage, target="example.com", collected_at=datetime.now(timezone.utc),
        payload=payload, client_meta=ClientMeta(url="https://example.com", ua="Mozilla/5.0"),
        op_id=op_id, client_id="c_test_store",
    )


@pytest.mark.asyncio
async def test_sqlite_repository_lifecycle(tmp_path):
    """GT-2: upsert→get 라운드트립 + (task_id,stage) 멱등(2회 upsert→1건) + stats 카운트."""
    test_db_url = f"sqlite:///{tmp_path / 'store.db'}"
    
    # Initialize DB schema
    await init_db(test_db_url)
    
    repo = SqliteCollectionRepository(test_db_url)
    
    task_id = str(uuid4())
    envelope1 = CollectionEnvelope(
        task_id=task_id,
        stage="action",
        target="example.com",
        collected_at=datetime.now(timezone.utc),
        payload={"scraped_items": 10},
        client_meta=ClientMeta(url="https://example.com", ua="Mozilla/5.0"),
        op_id="op_test_store",
        client_id="c_test_store",
    )
    
    # 1. Test upsert
    await repo.upsert(envelope1)
    
    # 2. Test get
    records = await repo.get(task_id)
    assert len(records) == 1
    assert records[0].task_id == task_id
    assert records[0].stage == "action"
    assert records[0].payload == {"scraped_items": 10}
    
    # 3. Test idempotency (upsert same task_id and stage should update/overwrite, not insert duplicate)
    envelope2 = CollectionEnvelope(
        task_id=task_id,
        stage="action",
        target="example.com",
        collected_at=datetime.now(timezone.utc),
        payload={"scraped_items": 15}, # Updated value
        client_meta=ClientMeta(url="https://example.com", ua="Mozilla/5.0"),
        op_id="op_test_store",
        client_id="c_test_store",
    )
    await repo.upsert(envelope2)
    
    records_after = await repo.get(task_id)
    assert len(records_after) == 1
    assert records_after[0].payload == {"scraped_items": 15}
    
    # 4. Test multiple stages (action + script)
    envelope_script = CollectionEnvelope(
        task_id=task_id,
        stage="script",
        target="example.com",
        collected_at=datetime.now(timezone.utc),
        payload={"title": "Example Page"},
        client_meta=ClientMeta(url="https://example.com", ua="Mozilla/5.0"),
        op_id="op_test_store",
        client_id="c_test_store",
    )
    await repo.upsert(envelope_script)
    
    all_stages = await repo.get(task_id)
    assert len(all_stages) == 2
    
    # 5. Test stats
    stats_data = await repo.stats()
    assert "example.com" in stats_data
    assert stats_data["example.com"]["action"] == 1
    assert stats_data["example.com"]["script"] == 1


@pytest.mark.asyncio
async def test_upsert_does_not_let_another_op_overwrite_GT_hardening(tmp_path):
    """GT-hardening: 같은 (task_id, stage) 라도 다른 op 의 제출은 기존 기록을 덮어쓰거나 가로채지 못한다.
    같은 op 의 재제출(received → stored 전이 등)은 그대로 갱신된다."""
    url = f"sqlite:///{tmp_path / 'store.db'}"
    await init_db(url)
    repo = SqliteCollectionRepository(url)
    task_id = str(uuid4())

    await repo.upsert(_env(task_id, "op_owner", {"v": 1}))
    await repo.upsert(_env(task_id, "op_attacker", {"v": "hijacked"}))
    rec = (await repo.get(task_id))[0]
    assert rec.payload == {"v": 1}

    await repo.upsert(_env(task_id, "op_owner", {"v": 2}), status="stored")
    assert (await repo.get(task_id))[0].payload == {"v": 2}
