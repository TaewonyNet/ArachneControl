from abc import ABC, abstractmethod
from typing import Any
from uuid import UUID

from arachne.domain.schemas import CollectionEnvelope, CollectionRecord


class ICollectionRepository(ABC):
    """
    Interface for the collection storage repository.
    Handles storing and retrieving collected page data (stages).
    """

    @abstractmethod
    async def upsert(self, envelope: CollectionEnvelope, status: str = "stored") -> None:
        """
        Inserts or updates a CollectionEnvelope in the database with a given status.
        Must enforce idempotency based on (task_id, stage).
        """
        pass

    @abstractmethod
    async def get(
        self, task_id: UUID | str, stage: str | None = None
    ) -> list[CollectionRecord]:
        """
        Retrieves matching CollectionRecord(s) by task_id (status 포함 read model).
        If stage is provided, filters by the specific stage.
        Should return an empty list or raise an appropriate error if not found.
        """
        pass

    @abstractmethod
    async def stats(self) -> dict[str, Any]:
        """
        Returns stats about collected data (e.g., number of documents per target, status counts).
        """
        pass


class IIngestQueue(ABC):
    """
    Interface for the ingest queue to decouple API collection ingestion from database persistence.
    Allows for easy swapping between InMemoryQueue and scale-out message queues like RabbitMQ.
    """

    @abstractmethod
    async def publish(self, envelope: CollectionEnvelope) -> None:
        """
        Publishes a CollectionEnvelope record to the ingestion queue.
        """
        pass

    @abstractmethod
    async def consume(self) -> CollectionEnvelope:
        """
        Consumes a single CollectionEnvelope record from the queue.
        Blocks or waits as appropriate until a record is available.
        """
        pass
