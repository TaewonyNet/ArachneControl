# pyright: reportUnknownVariableType=false, reportUnknownMemberType=false, reportUnknownArgumentType=false, reportCallInDefaultInitializer=false, reportExplicitAny=false, reportAny=false
from uuid import uuid4
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from arachne.config import Settings
from arachne.api.deps import get_settings, get_telemetry, TelemetryTracker
from arachne.domain.schemas import TaskPayload

router = APIRouter()

@router.get("/agent/payload", response_model=TaskPayload)
async def get_payload(
    target: str = Query(..., description="Target domain"),
    settings: Settings = Depends(get_settings),
    telemetry: TelemetryTracker = Depends(get_telemetry),
) -> TaskPayload:
    # Validate target against settings.TARGETS whitelist
    targets = settings.TARGETS
    if not isinstance(targets, dict) or target not in targets:
        raise HTTPException(status_code=404, detail="Target not registered")

    target_config = targets[target]
    if not isinstance(target_config, dict):
        raise HTTPException(status_code=500, detail="Invalid target configuration")

    version_val = target_config.get("version", 1)
    version = int(version_val) if isinstance(version_val, (int, str)) else 1

    script_val = target_config.get("script", "")
    script = str(script_val) if isinstance(script_val, str) else ""

    actions_val = target_config.get("actions", [])
    actions: list[dict[str, Any]] = []
    if isinstance(actions_val, list):
        for act in actions_val:
            if isinstance(act, dict):
                actions.append(act)

    # Generate unique task_id
    task_id = str(uuid4())
    
    payload = TaskPayload(
        task_id=task_id,
        target=target,
        version=version,
        script=script,
        actions=actions,
        collect_endpoint="/api/v1/collect",
        ttl_seconds=300
    )
    # D-counter: payload 발행 시 published 카운터 증가
    telemetry.increment("published")
    return payload

@router.get("/agent/payload.js")
async def get_payload_js(
    target: str = Query(..., description="Target domain"),
    settings: Settings = Depends(get_settings),
    telemetry: TelemetryTracker = Depends(get_telemetry),
) -> Response:
    # Validate target against settings.TARGETS whitelist
    targets = settings.TARGETS
    if not isinstance(targets, dict) or target not in targets:
        raise HTTPException(status_code=404, detail="Target not registered")

    target_config = targets[target]
    if not isinstance(target_config, dict):
        raise HTTPException(status_code=500, detail="Invalid target configuration")

    version_val = target_config.get("version", 1)
    version = int(version_val) if isinstance(version_val, (int, str)) else 1

    script_val = target_config.get("script", "")
    script = str(script_val) if isinstance(script_val, str) else ""

    actions_val = target_config.get("actions", [])
    actions: list[dict[str, Any]] = []
    if isinstance(actions_val, list):
        for act in actions_val:
            if isinstance(act, dict):
                actions.append(act)

    # Generate unique task_id
    task_id = str(uuid4())
    
    payload = TaskPayload(
        task_id=task_id,
        target=target,
        version=version,
        script=script,
        actions=actions,
        collect_endpoint="/api/v1/collect",
        ttl_seconds=300
    )
    
    payload_json = payload.model_dump_json()
    js_content = f"_aaq.push({payload_json});"

    # D-counter: payload 발행 시 published 카운터 증가
    telemetry.increment("published")
    return Response(content=js_content, media_type="application/javascript")
