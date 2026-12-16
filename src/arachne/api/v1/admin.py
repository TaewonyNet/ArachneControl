# pyright: reportCallInDefaultInitializer=false, reportUnknownVariableType=false, reportUnknownMemberType=false, reportUnknownArgumentType=false, reportExplicitAny=false, reportAny=false
"""WebUI(관리 화면) — 탭: 현황 · 북마크릿 · 사이트 · 데이터 · 로그.

빌드 불요(바닐라 HTML/JS, 같은 오리진에서 fetch). 서버가 정적 서빙.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel

from arachne.adapters.log_buffer import LOG_BUFFER
from arachne.api.deps import CollectionRepo, get_repo, get_telemetry, TelemetryTracker
from arachne.config import settings
from arachne.domain.export import payload_records, rows_to_csv, table_rows

# 인증: admin_router는 main.py에서 blanket `Depends(require_admin)`로 보호된다.
# 관리 WebUI 정적 파일은 api/v1/ui.py(인증 불필요 — 비밀 없음, ENABLE_UI 로 켜고 끔).
# (구 import-시점 monkeypatch 제거 — 보안 정합성이 임포트 순서에 의존하지 않도록.)
router = APIRouter()


class TargetCreateRequest(BaseModel):
    host: str
    selector: str
    fields: list[str] = ["text"]


@router.post("/agent/targets")
async def create_target(
    body: TargetCreateRequest,
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """POST /agent/targets — 수집 사이트(타깃) 등록/수정. commands.js 가 즉시 반영."""
    return await repo.add_target(body.host, body.selector, body.fields)


@router.get("/agent/targets")
async def list_targets(
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """GET /agent/targets — 등록된 수집 사이트 목록."""
    return {"targets": await repo.list_targets()}


@router.delete("/agent/targets/{host}")
async def delete_target(
    host: str,
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """DELETE /agent/targets/{host} — 사이트 등록 해제(수집 데이터는 보존)."""
    removed = await repo.delete_target(host)
    return {"host": host, "removed": removed}


@router.get("/api/v1/collections")
async def list_collections(
    op: str | None = Query(None, description="operator token(주체) 필터"),
    target: str | None = Query(None, max_length=253, description="사이트(호스트네임) 필터"),
    limit: int = Query(50, ge=1, le=500),
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """GET /api/v1/collections — 최근 수집 데이터(WebUI 데이터 확인)."""
    rows = await repo.list_collections(op_id=op or None, limit=limit, target=target or None)
    for r in rows:  # 화면용 표(데이터 탭) — 묶는 규칙은 내보내기와 같다(domain/export.py)
        recs = payload_records(r.get("payload") or {})
        r["source"] = (r.get("payload") or {}).get("source") or "site"
        r["record_count"] = len(recs)
        r["records"] = recs[:20]
    return {"count": len(rows), "collections": rows}


@router.get("/api/v1/collections/export")
async def export_collections(
    format: Literal["csv", "json"] = Query("csv"),
    op: str | None = Query(None, description="operator token(주체) 필터"),
    target: str | None = Query(None, max_length=253, description="사이트(호스트네임) 필터"),
    limit: int = Query(5000, ge=1, le=50000, description="최근 수집 행 수 상한"),
    repo: CollectionRepo = Depends(get_repo),
) -> Response:
    """GET /api/v1/collections/export — 수집 데이터를 표(상품 하나 = 한 줄)로 내려받기.

    열: received_at·target·source(site=사이트 등록 수집, extract=추출) + 수집 필드(text·href …).
    CSV 는 엑셀용 BOM·수식 주입 방지(domain/export.py).
    """
    rows = await repo.list_collections(op_id=op or None, limit=limit, target=target or None)
    columns, table = table_rows(rows)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    if format == "json":
        body = json.dumps({"columns": columns, "rows": table}, ensure_ascii=False, default=str)
        media, ext = "application/json", "json"
    else:
        body, media, ext = rows_to_csv(columns, table), "text/csv; charset=utf-8", "csv"
    return Response(content=body, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="arachne-{stamp}.{ext}"'})


@router.delete("/api/v1/collections")
async def delete_collection(
    task_id: str = Query(...),
    stage: str = Query(...),
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """DELETE /api/v1/collections?task_id=&stage= — 수집 데이터 1건 삭제."""
    return {"task_id": task_id, "stage": stage, "removed": await repo.delete_collection(task_id, stage)}


@router.post("/admin/reprocess")
async def reprocess_received(
    repo: CollectionRepo = Depends(get_repo),
    telemetry: TelemetryTracker = Depends(get_telemetry),
) -> dict[str, Any]:
    """POST /admin/reprocess — 'received'에 멈춘 수집을 'stored'로 복구(워커/큐 실패 복원)."""
    n = await repo.reprocess_received()
    if n:
        telemetry.increment("stored", n)
    return {"reprocessed": n}


@router.post("/admin/retention/purge")
async def purge_retention(
    days: int = Query(0, ge=0, description="0이면 RETENTION_DAYS 설정값 사용, 명시 시 그 값으로 즉시 실행"),
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """POST /admin/retention/purge — received_at 기준 N일 지난 수집 데이터 일괄 삭제(specs/08 §3).
    `days` 생략 시 서버 설정(`RETENTION_DAYS`, 기본 0=무제한 보존)을 따른다."""
    effective_days = days if days > 0 else settings.RETENTION_DAYS
    purged = await repo.purge_older_than(effective_days)
    return {"days": effective_days, "purged": purged}


@router.get("/admin/logs")
async def get_logs(
    limit: int = Query(100, ge=1, le=500),
) -> dict[str, Any]:
    """GET /admin/logs — 서버 인메모리 로그(최근 limit개, WebUI 로그 확인)."""
    records = LOG_BUFFER.records(limit=limit)
    return {"count": len(records), "logs": records}
