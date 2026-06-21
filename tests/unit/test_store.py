import pytest
from datetime import datetime, timezone
from uuid import uuid4
from arachne.domain.schemas import CollectionEnvelope, ClientMeta

# We expect this import to fail or the implementation to be missing initially
from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository
from arachne.adapters.store.db import init_db

@pytest.mark.asyncio
async def test_sqlite_repository_lifecycle():
    """GT-2: upsert→get 라운드트립 + (task_id,stage) 멱등(2회 upsert→1건) + stats 카운트."""
    # We will use an in-memory db or a temp file db. Let's pass a test db URL.
    import os
    if os.path.exists("test_arachne.db"):
        os.remove("test_arachne.db")
    if os.path.exists("test_arachne.db-wal"):
        os.remove("test_arachne.db-wal")
    if os.path.exists("test_arachne.db-shm"):
        os.remove("test_arachne.db-shm")
    test_db_url = "sqlite:///test_arachne.db"
    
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

    if os.path.exists("test_arachne.db"):
        os.remove("test_arachne.db")
    if os.path.exists("test_arachne.db-wal"):
        os.remove("test_arachne.db-wal")
    if os.path.exists("test_arachne.db-shm"):
        os.remove("test_arachne.db-shm")
