# pyright: reportCallInDefaultInitializer=false, reportUnknownVariableType=false, reportUnknownMemberType=false, reportUnknownArgumentType=false, reportExplicitAny=false, reportAny=false
"""라이브 교정 제어 파이프 (specs/17).

북마크릿(op)별 명령 큐 + 폴링 + 결과 채널. CORS-free(JSONP·이미지 비콘).
- loader(페이지): poll.js 로 trial/pick 명령 수신, trial.json 으로 결과 회신.
- UI(콘솔): trial/pick 투입, session 으로 연결·결과 조회, rule 로 규칙 확정.
"""
from __future__ import annotations

import json
import logging
import re
import secrets
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ValidationError

from arachne.adapters.session_registry import SESSIONS
from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository
from arachne.api.deps import get_repo, require_admin
from arachne.domain.actions import FrameExtractAction, FrameTourAction, parse_action

router = APIRouter()
logger = logging.getLogger("arachne")

_CB_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$.]*$")

_DEFAULT_PORT = {"http": 80, "https": 443}


def _origin(url: str) -> tuple[str, str, int] | None:
    """URL → (scheme, host, port) origin 튜플. 기본 포트 정규화. 파싱 불가면 None."""
    try:
        p = urlparse(url)
        if not p.scheme or not p.hostname:
            return None
        return (p.scheme, p.hostname, p.port or _DEFAULT_PORT.get(p.scheme, 0))
    except Exception:
        return None


class TrialRequest(BaseModel):
    selector: str
    fields: list[str] = ["text", "href"]


class PickRequest(BaseModel):
    on: bool = True


class RuleRequest(BaseModel):
    host: str
    selector: str
    fields: list[str] = ["text", "href"]


# --- loader(페이지) 측 — 개방 ------------------------------------------

@router.get("/agent/poll.js")
async def poll_js(
    op: str = Query(...),
    cb: str = Query("arachnePoll"),
) -> Response:
    """GET /agent/poll.js?op=&cb= — 대기 명령 JSONP. 어드민 비활성이면 stop(교정 중에만 폴링)."""
    callback = cb if _CB_RE.match(cb) else "arachnePoll"
    commands = SESSIONS.drain(op)  # last_poll 갱신(연결). 대기 명령은 절대 드롭 안 함.
    admin_active = SESSIONS.admin_active(op)
    if not commands and not admin_active and SESSIONS.admin_left(op):
        # 대기 명령이 없고 어드민도 이탈 → 'idle' 신호(로더는 느린 하트비트로 전환,
        # 절대 죽지 않음). 어드민 복귀 시 다시 fast. (교정 중에만 빠른 폴링)
        commands = [{"cmd": "idle"}]
    # 로그 폭주 방지: 실제 명령 전달 시에만 INFO, 루틴 빈/idle 폴은 DEBUG.
    real = [c for c in commands if c.get("cmd") != "idle"]
    if real:
        logger.info("[pipe] poll op=%s → %d개 명령 전달", op, len(real))
    else:
        logger.debug("[pipe] poll op=%s (대기/idle, admin_active=%s)", op, admin_active)
    js = f"{callback}({json.dumps(commands, ensure_ascii=False)});"
    return Response(content=js, media_type="application/javascript")


@router.get("/api/v1/trial.json", status_code=202)
async def trial_result(
    envelope: str = Query(..., description="URL-encoded JSON: {op, host, selector, payload}"),
    repo: SqliteCollectionRepository = Depends(get_repo),
) -> dict[str, str]:
    """GET /api/v1/trial.json — loader가 교정/클릭-픽 결과 회신(이미지 비콘)."""
    try:
        data = json.loads(envelope)
        op = str(data["op"])
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid trial envelope: {e}")
    host = data.get("host")
    selector = data.get("selector")
    payload = data.get("payload") or {}
    # 교정 히스토리(분리 저장) + 라이브 세션 최신 결과
    await repo.add_trial(op, host, selector, payload)
    SESSIONS.set_result(op, {"host": host, "selector": selector, "payload": payload})
    return {"status": "ok"}


# --- UI(콘솔) 측 — 관리 가드 ------------------------------------------

@router.post("/agent/trial", dependencies=[Depends(require_admin)])
async def enqueue_trial(op: str = Query(...), body: TrialRequest = TrialRequest(selector="")) -> dict[str, Any]:
    """POST /agent/trial?op= — 셀렉터 시도 명령 투입(라이브 collect)."""
    SESSIONS.enqueue(op, {"cmd": "trial-collect", "selector": body.selector, "fields": body.fields})
    return {"queued": True, "op": op}


@router.post("/agent/pick", dependencies=[Depends(require_admin)])
async def enqueue_pick(op: str = Query(...), body: PickRequest = PickRequest()) -> dict[str, Any]:
    """POST /agent/pick?op= — 클릭-픽 모드 토글(요소 클릭 → 즉시 수집)."""
    SESSIONS.enqueue(op, {"cmd": "pick", "on": body.on})
    return {"queued": True, "op": op, "on": body.on}


@router.get("/agent/session", dependencies=[Depends(require_admin)])
async def get_session(
    op: str = Query(...),
    repo: SqliteCollectionRepository = Depends(get_repo),
) -> dict[str, Any]:
    """GET /agent/session?op= — 연결 상태 + 최신 결과 + 저장 규칙 + 교정 히스토리.

    이 호출이 어드민 활성을 갱신(이 동안만 loader가 폴링 유지).
    """
    SESSIONS.mark_admin(op)
    status = SESSIONS.status(op)
    status["rule"] = await repo.get_op_rule(op)
    status["trials"] = await repo.list_trials(op, limit=20)
    logger.info("[pipe] session(admin) op=%s connected=%s", op, status["connected"])
    return status


@router.post("/agent/action", dependencies=[Depends(require_admin)])
async def enqueue_action(
    op: str = Query(...),
    body: dict[str, Any] = Body(...),
    repo: SqliteCollectionRepository = Depends(get_repo),
) -> dict[str, Any]:
    """POST /agent/action?op= — 타입 액션 1개 투입(화이트리스트 검증, script 금지)."""
    try:
        validated = parse_action(body)
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=f"허용되지 않은 액션: {e}")
    # frame_extract/frame_tour 서버측 same-origin 방어(specs/22 §6): op의 최근 client_meta.url
    # origin과 다른 origin의 iframe 추출은 422로 거부(클라 검증 우회 대비 심층 방어). 최근 url을
    # 모르면(수집 이력 없음) 통과 — 클라이언트 origin 검증에 맡긴다.
    if isinstance(validated, (FrameExtractAction, FrameTourAction)):
        ref = await repo.last_client_url(op)
        ref_origin = _origin(ref) if ref else None
        if ref_origin:
            urls = [validated.url] if isinstance(validated, FrameExtractAction) else validated.urls
            for u in urls:
                uo = _origin(u)
                if uo and uo != ref_origin:
                    raise HTTPException(
                        status_code=422,
                        detail=f"frame cross-origin 차단: {u} ≠ {ref} origin",
                    )
    SESSIONS.enqueue(op, {"cmd": "action", "spec": validated.model_dump()})
    logger.info("[pipe] action 투입 op=%s action=%s", op, validated.action)
    return {"queued": True, "op": op, "action": validated.action}


@router.get("/api/v1/action-result.json", status_code=202)
async def action_result(
    envelope: str = Query(..., description="{op, action, verify}"),
) -> dict[str, str]:
    """GET /api/v1/action-result.json — loader가 액션 실행 + 행위 검증 결과 회신."""
    try:
        data = json.loads(envelope)
        op = str(data["op"])
    except Exception as e:
        raise HTTPException(status_code=422, detail=f"Invalid action result: {e}")
    SESSIONS.set_result(op, {
        "action": data.get("action"),
        "verify": data.get("verify"),
        "payload": data.get("payload"),
    })
    return {"status": "ok"}


class RecipeRequest(BaseModel):
    recipe_id: str | None = None
    site_id: str | None = None
    host: str | None = None  # 주어지면 서버가 site_id로 해석(불투명 인덱스)
    name: str
    steps: list[dict[str, Any]] = []
    extract: dict[str, Any] | None = None


@router.post("/agent/recipes", dependencies=[Depends(require_admin)])
async def save_recipe_ep(
    op: str = Query(default=""),
    body: RecipeRequest = RecipeRequest(name=""),
    repo: SqliteCollectionRepository = Depends(get_repo),
) -> dict[str, Any]:
    """POST /agent/recipes — 이름붙은 레시피 저장(site_id 귀속, 사이트당 N개)."""
    # 액션 검증(저장 전, 화이트리스트)
    for step in body.steps:
        try:
            parse_action(step)
        except ValidationError as e:
            raise HTTPException(status_code=422, detail=f"잘못된 액션 단계: {e}")
    # host 주어지면 site_id 해석(불투명 인덱스 유지). host는 적용 대상 라벨로도 저장.
    site_id = body.site_id
    if site_id is None and body.host:
        site_id = await repo.resolve_site(body.host)
    rid = body.recipe_id or ("r_" + secrets.token_hex(6))
    return await repo.save_recipe(rid, site_id, body.host, body.name, body.steps, body.extract, op or None)


@router.delete("/agent/recipes/{recipe_id}", dependencies=[Depends(require_admin)])
async def delete_recipe_ep(
    recipe_id: str,
    repo: SqliteCollectionRepository = Depends(get_repo),
) -> dict[str, Any]:
    """DELETE /agent/recipes/{id} — 레시피 삭제."""
    return {"recipe_id": recipe_id, "removed": await repo.delete_recipe(recipe_id)}


@router.get("/agent/recipes", dependencies=[Depends(require_admin)])
async def list_recipes_ep(
    site_id: str | None = Query(default=None),
    repo: SqliteCollectionRepository = Depends(get_repo),
) -> dict[str, Any]:
    """GET /agent/recipes?site_id= — 사이트의 레시피 목록(사이트당 N)."""
    return {"recipes": await repo.list_recipes(site_id)}


@router.get("/agent/recipes/{recipe_id}", dependencies=[Depends(require_admin)])
async def get_recipe_ep(
    recipe_id: str,
    repo: SqliteCollectionRepository = Depends(get_repo),
) -> dict[str, Any]:
    """GET /agent/recipes/{id} — 단건 레시피."""
    r = await repo.get_recipe(recipe_id)
    if r is None:
        raise HTTPException(status_code=404, detail="레시피 없음")
    return r


@router.post("/agent/rule", dependencies=[Depends(require_admin)])
async def save_rule(
    op: str = Query(...),
    body: RuleRequest = RuleRequest(host="", selector=""),
    repo: SqliteCollectionRepository = Depends(get_repo),
) -> dict[str, Any]:
    """POST /agent/rule?op= — 교정 완료 규칙을 op에 1:1 저장."""
    return await repo.set_op_rule(op, body.host, body.selector, body.fields)
