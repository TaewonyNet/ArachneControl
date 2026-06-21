import asyncio
import logging

from arachne.domain.interfaces import IIngestQueue
from arachne.domain.schemas import CollectionEnvelope

logger = logging.getLogger("arachne")

# 큐 상한(backpressure) — 워커 적체 시 무한 메모리 증가 방지.
# 가득 차면 publish는 드롭한다(데이터는 write-ahead로 received 상태 안전 → reprocess 복구).
DEFAULT_MAX_QUEUE = 10000


class InMemoryQueue(IIngestQueue):
    """asyncio.Queue 기반 인메모리 큐(단일 프로세스). maxsize로 메모리 상한."""

    def __init__(self, maxsize: int = DEFAULT_MAX_QUEUE) -> None:
        self._queue: asyncio.Queue[CollectionEnvelope] = asyncio.Queue(maxsize=maxsize)

    async def publish(self, envelope: CollectionEnvelope) -> None:
        """큐에 적재(논블로킹). 가득 차면 드롭 — collect를 막지 않음(데이터는 received로 보존)."""
        try:
            self._queue.put_nowait(envelope)
        except asyncio.QueueFull:
            logger.warning(
                "큐 가득참(maxsize 초과) — task=%s 드롭(received 유지, reprocess로 복구)",
                envelope.task_id,
            )
            # 관측성: 드롭을 카운터로 노출(/status). 운영자가 큐 포화를 인지하고
            # reprocess(기동 자동 복구 + 수동 /admin/reprocess)로 복구하도록.
            try:
                from arachne.api.deps import telemetry
                telemetry.increment("queue_dropped")
            except Exception:
                pass

    async def consume(self) -> CollectionEnvelope:
        """큐에서 1건 소비(비어있으면 비동기 대기)."""
        return await self._queue.get()
