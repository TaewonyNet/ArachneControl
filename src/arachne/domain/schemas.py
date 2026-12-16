from datetime import datetime, timezone
from typing import Any
from uuid import UUID
from pydantic import BaseModel, Field, field_validator
from typing_extensions import Literal
from typing import Optional
from typing_extensions import Annotated
from pydantic import StringConstraints

# 공개(무인증) API로 들어와 관리 UI에 그려지는 식별자(op_id·client_id·task_id)의 허용 문자.
# 따옴표·꺾쇠·공백을 막아 저장형 XSS의 재료가 되지 않게 한다(UI 이스케이프와 이중 방어).
SAFE_ID_PATTERN = r"^[A-Za-z0-9_.:\-]{1,128}$"
SafeId = Annotated[str, StringConstraints(pattern=SAFE_ID_PATTERN)]


def _ensure_utc(v: Any) -> Any:
    """naive datetime을 UTC-aware로 정규화(collected_at 포맷 일관성).

    클라가 보낸 collected_at이 tz 정보 없이 들어오면 isoformat() 출력이 오프셋 없는
    문자열이 되어 레코드마다 포맷이 갈린다. UTC로 가정해 항상 오프셋(+00:00, Z 등가)을
    붙인다. 이미 tz-aware면 그대로 둔다(가공 안 함).
    """
    if isinstance(v, datetime) and v.tzinfo is None:
        return v.replace(tzinfo=timezone.utc)
    return v


class ClientMeta(BaseModel):
    url: str = Field(..., description="The URL of the client target page")
    ua: str = Field(..., description="The user agent of the client browser")


class ClientProfile(BaseModel):
    """POST /agent/register 응답 및 clients 테이블 read model."""
    op_id: str = Field(..., description="Operator token (북마크릿 주체)")
    client_id: str = Field(..., description="익명 랜덤 도메인별 세션 식별자")
    is_new: bool = Field(..., description="최초 등록이면 True")
    seen_count: int = Field(..., description="누적 방문 횟수")
    first_seen: datetime = Field(..., description="최초 등록 시각")
    last_seen: datetime = Field(..., description="마지막 등록/갱신 시각")
    personalization: dict[str, Any] = Field(default_factory=dict, description="개인화 데이터(1차 빈 dict)")


class TaskPayload(BaseModel):
    task_id: UUID | SafeId = Field(
        ..., description="Unique identifier for the task"
    )
    target: str = Field(..., description="The target hostname or domain")
    version: int = Field(..., description="The version of the payload/script")
    script: str = Field(
        ..., description="The dynamic JavaScript script to be executed"
    )
    actions: list[dict[str, Any]] = Field(
        ..., description="List of actions to be executed by the client"
    )
    collect_endpoint: str = Field(
        ..., description="The endpoint where collected data should be submitted"
    )
    ttl_seconds: int = Field(
        ..., description="Time to live in seconds for the task"
    )


class CollectionEnvelope(BaseModel):
    task_id: UUID | str = Field(
        ..., description="Unique identifier for the corresponding task"
    )
    stage: Literal["action", "script"] = Field(
        ..., description="The current stage of collection: action or script"
    )
    target: str = Field(..., description="The target hostname or domain")
    collected_at: datetime = Field(
        ..., description="Timestamp when the data was collected on the client"
    )
    payload: dict[str, Any] = Field(
        ..., description="The raw scraped/extracted payload data"
    )
    client_meta: ClientMeta = Field(
        ..., description="Client environment metadata (URL, User Agent)"
    )
    op_id: SafeId = Field(..., description="Operator token (주체 귀속, 필수)")
    client_id: SafeId = Field(..., description="도메인별 익명 세션 식별자 (필수)")

    _normalize_collected_at = field_validator("collected_at", mode="before")(_ensure_utc)


class CollectionRecord(BaseModel):
    """GET /api/v1/collect/{task_id} 응답의 각 stage read model.
    CollectionEnvelope에 status·received_at·processed_at을 추가한다.
    """
    task_id: UUID | str
    stage: Literal["action", "script"]
    target: str
    collected_at: datetime
    payload: dict[str, Any]
    client_meta: ClientMeta
    status: str = Field(..., description="received | stored | failed")
    received_at: Optional[datetime] = None
    processed_at: Optional[datetime] = None
