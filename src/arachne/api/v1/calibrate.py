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

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ValidationError

from arachne.adapters.blob_store import BLOBS, MAX_BLOB_BYTES
from arachne.adapters.session_registry import SESSIONS
from arachne.api.deps import CollectionRepo, get_repo, require_admin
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
    repo: CollectionRepo = Depends(get_repo),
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
    repo: CollectionRepo = Depends(get_repo),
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
    repo: CollectionRepo = Depends(get_repo),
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


@router.get("/api/v1/blob-chunk.json", status_code=202)
async def upload_blob_chunk(
    op: str = Query(...),
    upload_id: str = Query(...),
    idx: int = Query(...),
    total: int = Query(...),
    content_type: str = Query(default="application/octet-stream"),
    data: str = Query(...),
) -> dict[str, Any]:
    """GET /api/v1/blob-chunk.json — fetch_image 청크 업로드(`<img src>` GET 비콘 경유).

    실측(grok.com): 대상 사이트 CSP `connect-src`가 임의 외부 도메인 fetch()를 차단해도
    `img-src`는 `https:` 와일드카드를 두는 경우가 흔하다 — action-result.json과 동일한
    "GET 비콘으로 CSP 우회" 패턴을 재사용. HTTP/2 헤더 크기 실측 상한(~65KB) 안에 들도록
    클라이언트가 base64를 여러 조각으로 나눠 순차 전송하고, 서버는 `idx`/`total`로
    재조립한다(`adapters/blob_store.py`). 조각이 다 모이면 last_result에 성공 기록.
    """
    if total < 1 or not (0 <= idx < total):
        raise HTTPException(status_code=422, detail="잘못된 청크 인덱스")
    blob_id = BLOBS.add_chunk(op, upload_id, idx, total, content_type, data)
    if blob_id is not None:
        SESSIONS.set_result(op, {
            "action": "fetch_image",
            "verify": {"ok": True, "blob_id": blob_id, "content_type": content_type},
            "payload": None,
        })
        logger.info("[pipe] blob 청크 조립 완료 op=%s blob_id=%s", op, blob_id)
    return {"status": "ok"}


@router.post("/agent/blob")
async def upload_blob(request: Request, op: str = Query(...)) -> dict[str, Any]:
    """POST /agent/blob?op= — 로더가 fetch_image로 받은 바이너리 업로드(specs/17 §2).

    client-facing 공개 엔드포인트(무인증) — action-result.json과 동일한 신뢰 경계다.
    op 토큰이 사실상의 캡(capability)이고, 로더는 admin 토큰을 임베드하지 않는다
    (D-token-priority 유지 — 클라 비유출).
    """
    body = await request.body()
    if len(body) > MAX_BLOB_BYTES:
        raise HTTPException(status_code=413, detail="블롭 용량 초과")
    content_type = request.headers.get("content-type", "application/octet-stream")
    blob_id = BLOBS.put(op, body, content_type)
    SESSIONS.set_result(op, {
        "action": "fetch_image",
        "verify": {"ok": True, "blob_id": blob_id, "content_type": content_type, "size": len(body)},
        "payload": None,
    })
    logger.info("[pipe] blob 업로드 op=%s blob_id=%s size=%d", op, blob_id, len(body))
    return {"ok": True, "blob_id": blob_id}


@router.get("/agent/blob/{blob_id}", dependencies=[Depends(require_admin)])
async def download_blob(blob_id: str, op: str = Query(...)) -> Response:
    """GET /agent/blob/{id}?op= — 운영자/브리지가 업로드된 블롭을 내려받음(admin 인증)."""
    got = BLOBS.get(blob_id, op)
    if got is None:
        raise HTTPException(status_code=404, detail="블롭을 찾을 수 없거나 만료됨")
    data, content_type = got
    return Response(content=data, media_type=content_type)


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
    repo: CollectionRepo = Depends(get_repo),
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
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """DELETE /agent/recipes/{id} — 레시피 삭제."""
    return {"recipe_id": recipe_id, "removed": await repo.delete_recipe(recipe_id)}


@router.get("/agent/recipes", dependencies=[Depends(require_admin)])
async def list_recipes_ep(
    site_id: str | None = Query(default=None),
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """GET /agent/recipes?site_id= — 사이트의 레시피 목록(사이트당 N)."""
    return {"recipes": await repo.list_recipes(site_id)}


@router.get("/agent/recipes/{recipe_id}", dependencies=[Depends(require_admin)])
async def get_recipe_ep(
    recipe_id: str,
    repo: CollectionRepo = Depends(get_repo),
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
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """POST /agent/rule?op= — 교정 완료 규칙을 op에 1:1 저장."""
    return await repo.set_op_rule(op, body.host, body.selector, body.fields)
