# pyright: reportCallInDefaultInitializer=false, reportUnknownVariableType=false, reportUnknownMemberType=false, reportUnknownArgumentType=false, reportExplicitAny=false, reportAny=false
import json
import logging
import re
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from arachne.domain.schemas import CollectionEnvelope
from arachne.domain.interfaces import ICollectionRepository, IIngestQueue
from arachne.api.deps import CollectionRepo, get_repo, get_queue, get_telemetry, TelemetryTracker

router = APIRouter()
logger = logging.getLogger("arachne")

# JSONP 콜백명 화이트리스트(JS 주입 차단)
_CB_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$.]*$")
# 비콘 페이로드 상한(DoS 방지). CORS-free GET 비콘의 envelope 길이 제한.
MAX_ENVELOPE_BYTES = 256 * 1024

@router.put("/api/v1/collect", status_code=status.HTTP_202_ACCEPTED)
async def collect_put(
    envelope: CollectionEnvelope,
    repo: ICollectionRepository = Depends(get_repo),
    queue: IIngestQueue = Depends(get_queue),
    telemetry: TelemetryTracker = Depends(get_telemetry),
) -> dict[str, str]:
    telemetry.increment("received")
    if len(json.dumps(envelope.payload)) > MAX_ENVELOPE_BYTES:
        telemetry.increment("errors")
        raise HTTPException(status_code=413, detail="페이로드가 너무 큽니다")
    try:
        # D-10 write-ahead pattern: synchronously upsert with status="received"
        await repo.upsert(envelope, status="received")

        # Publish to queue (published 카운터는 command.py 발행 시에만 증가 — D-counter)
        await queue.publish(envelope)
    except Exception as e:
        telemetry.increment("errors")
        logger.error("collect PUT 처리 오류 task=%s: %s", envelope.task_id, e)
        raise HTTPException(status_code=500, detail="서버 처리 오류")

    return {
        "task_id": str(envelope.task_id),
        "stage": envelope.stage,
        "status": "queued"
    }

@router.get("/api/v1/collect.json", status_code=status.HTTP_202_ACCEPTED)
async def collect_get_beacon(
    envelope: str = Query(..., description="URL-encoded JSON string of CollectionEnvelope"),
    repo: ICollectionRepository = Depends(get_repo),
    queue: IIngestQueue = Depends(get_queue),
    telemetry: TelemetryTracker = Depends(get_telemetry),
) -> dict[str, str]:
    telemetry.increment("received")
    if len(envelope) > MAX_ENVELOPE_BYTES:
        telemetry.increment("errors")
        raise HTTPException(status_code=413, detail="페이로드가 너무 큽니다")
    try:
        parsed_json = json.loads(envelope)
        parsed_envelope = CollectionEnvelope(**parsed_json)
    except Exception:
        telemetry.increment("errors")
        raise HTTPException(status_code=422, detail="봉투 형식이 올바르지 않습니다")

    try:
        # D-10 write-ahead pattern
        await repo.upsert(parsed_envelope, status="received")

        # Publish to queue (published 카운터는 command.py 발행 시에만 증가 — D-counter)
        await queue.publish(parsed_envelope)
    except Exception as e:
        telemetry.increment("errors")
        logger.error("collect.json 처리 오류 task=%s: %s", parsed_envelope.task_id, e)
        raise HTTPException(status_code=500, detail="서버 처리 오류")

    return {
        "task_id": str(parsed_envelope.task_id),
        "stage": parsed_envelope.stage,
        "status": "queued"
    }

@router.get("/api/v1/collect/{task_id}")
async def get_collected_stages(
    task_id: str,
    repo: ICollectionRepository = Depends(get_repo),
) -> dict[str, object]:
    uuid_val: UUID | str
    try:
        uuid_val = UUID(task_id)
    except ValueError:
        uuid_val = task_id

    envelopes = await repo.get(uuid_val)
    if not envelopes:
        raise HTTPException(status_code=404, detail="Task not found")

    return {
        "task_id": str(task_id),
        "stages": [env.model_dump() for env in envelopes]
    }


@router.get("/api/v1/sync.js")
async def sync_delta_jsonp(
    op: str = Query(..., description="operator token (주체 머지 키)"),
    target: str = Query(..., max_length=253, description="요청한 페이지의 호스트네임 — 그 사이트 데이터만"),
    since: str | None = Query(None, description="cursor: 이 ISO 시각 이후 델타만"),
    cb: str = Query("arachneSync", description="JSONP 콜백명"),
    repo: CollectionRepo = Depends(get_repo),
) -> Response:
    """GET /api/v1/sync.js?op=&target=&since=&cb= — CORS-free date-delta pull(specs/16 §7).

    서버=정본. since(cursor) 이후 수집 델타를 JSONP로 반환(connect-src/CORS 무관).
    클라 인터프리터가 콜백에서 site_id별 localStorage array 에 누적·cursor 갱신.
    """
    callback = cb if _CB_RE.match(cb) else "arachneSync"
    # 로더는 받은 델타를 "이 페이지"의 localStorage 에 쌓는다 → 이 사이트(별칭 포함) 것만 준다.
    # 다른 사이트에서 모은 데이터가 이 사이트의 저장소(그 사이트 JS 가 읽을 수 있음)로 넘어가지 않게.
    site_id = await repo.resolve_site(target.lower(), auto=False)
    delta = await repo.sync_delta(op, since, site_id=site_id) if site_id else []
    body = {"op": op, "since": since, "count": len(delta), "delta": delta}
    js = f"{callback}({json.dumps(body, ensure_ascii=False)});"
    return Response(content=js, media_type="application/javascript")
