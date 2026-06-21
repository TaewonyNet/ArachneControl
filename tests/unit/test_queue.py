import pytest
from datetime import datetime, timezone
from uuid import uuid4
from arachne.domain.schemas import CollectionEnvelope, ClientMeta

# This import should fail or be missing initially
from arachne.adapters.queue.memory_queue import InMemoryQueue

@pytest.mark.asyncio
async def test_in_memory_queue_operations():
    """GT-queue: 인메모리 큐 publish/consume 기본 동작 확인."""
    queue = InMemoryQueue()
    
    task_id = str(uuid4())
    envelope = CollectionEnvelope(
        task_id=task_id,
        stage="action",
        target="example.com",
        collected_at=datetime.now(timezone.utc),
        payload={"data": "test"},
        client_meta=ClientMeta(url="https://example.com", ua="pytest"),
        op_id="op_test_queue",
        client_id="c_test_queue",
    )
    
    # Test publish and consume
    await queue.publish(envelope)
    
    consumed = await queue.consume()
    assert consumed.task_id == task_id
    assert consumed.stage == "action"
    assert consumed.payload == {"data": "test"}


def _env(tid):
    return CollectionEnvelope(
        task_id=tid, stage="action", target="x",
        collected_at=datetime.now(timezone.utc), payload={},
        client_meta=ClientMeta(url="https://x", ua="t"),
        op_id="o", client_id="c",
    )


@pytest.mark.asyncio
async def test_queue_maxsize_drops_GT_queue():
    """GT-queue: maxsize 초과 시 publish는 드롭(블로킹/예외 없음) — backpressure."""
    q = InMemoryQueue(maxsize=2)
    await q.publish(_env("1"))
    await q.publish(_env("2"))
    await q.publish(_env("3"))  # 가득 → 드롭(예외/블로킹 없어야)
    a = await q.consume()
    b = await q.consume()
    assert {a.task_id, b.task_id} == {"1", "2"}, "3번째는 드롭되어야(backpressure)"
