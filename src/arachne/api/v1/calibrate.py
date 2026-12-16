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
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError

from arachne.adapters.blob_store import BLOBS, MAX_BLOB_BYTES
from arachne.adapters.mcp.tools import mcp_holds
from arachne.adapters.session_registry import SESSIONS
from arachne.api.deps import CollectionRepo, get_repo, require_admin
from arachne.domain.actions import StepsError, frame_origin_violation, parse_action, parse_steps
from arachne.domain.schemas import ClientMeta, CollectionEnvelope

router = APIRouter()
logger = logging.getLogger("arachne")

_CB_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$.]*$")


class TrialRequest(BaseModel):
    selector: str
    fields: list[str] = ["text", "href"]


class PickRequest(BaseModel):
    on: bool = True


class MobileRequest(BaseModel):
    """모바일 크기 창(CSS 픽셀). 휴대폰~태블릿 범위로 제한."""
    width: int = Field(default=390, ge=280, le=1280)
    height: int = Field(default=844, ge=400, le=1600)


class RuleRequest(BaseModel):
    host: str
    selector: str
    fields: list[str] = ["text", "href"]


# --- loader(페이지) 측 — 개방 ------------------------------------------

@router.get("/agent/poll.js")
async def poll_js(
    op: str = Query(...),
    cb: str = Query("arachnePoll"),
    u: str | None = Query(None, max_length=300),
) -> Response:
    """GET /agent/poll.js?op=&cb= — 대기 명령 JSONP. 어드민 비활성이면 stop(교정 중에만 폴링)."""
    callback = cb if _CB_RE.match(cb) else "arachnePoll"
    # last_poll 갱신(연결). 대기 명령은 절대 드롭 안 함. u(탭 주소)는 http(s)만 보관.
    url = u if u and u.startswith(("http://", "https://")) else None
    commands = SESSIONS.drain(op, url)
    # MCP 에이전트가 점유한 op 도 '관리자 있음' — 그래야 로더가 빠른 폴링을 유지한다.
    admin_active = SESSIONS.admin_active(op) or mcp_holds(op)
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


@router.post("/agent/mobile", dependencies=[Depends(require_admin)])
async def enqueue_mobile(op: str = Query(...), body: MobileRequest = MobileRequest()) -> dict[str, Any]:
    """POST /agent/mobile?op= — 연결된 대상 탭에 '모바일 크기 창으로 열기' 버튼을 띄운다.

    관리 화면이 연 창은 대상과 출처가 달라 로더를 심을 수 없다. 연결된 탭(대상과 같은 출처)이
    사용자 클릭으로 모바일 크기 창을 열고 로더를 넘겨 심는다(loader.ts openMobileWindow).
    """
    SESSIONS.enqueue(op, {"cmd": "mobile", "width": body.width, "height": body.height})
    return {"queued": True, "op": op, "width": body.width, "height": body.height}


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


async def _check_frame_origin(op: str, validated: Any, repo: Any) -> None:
    """frame_* 의 다른 출처 대상은 422(판정은 domain.actions.frame_origin_violation — MCP 와 공유)."""
    bad = frame_origin_violation(validated, await repo.last_client_url(op))
    if bad:
        raise HTTPException(status_code=422, detail=f"frame cross-origin 차단: {bad}")


class _ReplayBody(BaseModel):
    steps: list[dict[str, Any]]


@router.post("/agent/replay", dependencies=[Depends(require_admin)])
async def replay_steps(
    op: str = Query(...),
    body: _ReplayBody = Body(...),
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """POST /agent/replay?op= — 레시피 단계 전체를 검증한 뒤 한 번에 넣는다(교정 "전체 재생").

    MCP run_recipe 와 같은 검증(domain.actions.parse_steps). 틀린 단계가 하나라도 있으면 아무것도 안 넣는다.
    로더는 받은 순서대로 하나씩, 앞 결과가 서버에 닿은 뒤 다음을 실행한다.
    """
    try:
        validated = parse_steps(body.steps)
    except StepsError as e:
        raise HTTPException(status_code=422, detail=str(e))
    for v in validated:
        await _check_frame_origin(op, v, repo)
    for v in validated:
        SESSIONS.enqueue(op, {"cmd": "action", "spec": v.model_dump()})
    logger.info("[pipe] replay 투입 op=%s steps=%s", op, ",".join(v.action for v in validated))
    return {"queued": len(validated), "op": op, "actions": [v.action for v in validated]}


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
    await _check_frame_origin(op, validated, repo)
    SESSIONS.enqueue(op, {"cmd": "action", "spec": validated.model_dump()})
    logger.info("[pipe] action 투입 op=%s action=%s", op, validated.action)
    return {"queued": True, "op": op, "action": validated.action}


@router.get("/api/v1/action-result.json", status_code=202)
async def action_result(
    envelope: str = Query(..., description="{op, action, verify, u, cid}"),
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, str]:
    """GET /api/v1/action-result.json — loader가 액션 실행 + 행위 검증 결과 회신.

    extract 결과는 데이터 탭(collections)에도 저장한다 — 교정 재생·MCP 로 모은 목록이 화면 미리보기로
    끝나지 않게. 형태는 사이트 등록 수집과 같다(payload.items = [{field, value}]).
    """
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
    if data.get("action") == "extract":
        await _save_extract(repo, op, data)
    return {"status": "ok"}


async def _save_extract(repo: Any, op: str, data: dict[str, Any]) -> None:
    """extract 회신 → collections 1건(stored). 페이지 주소·탭 id 가 없거나 형식이 틀리면 저장하지 않는다."""
    verify = data.get("verify") or {}
    page = str(data.get("u") or "")
    host = urlparse(page).hostname if page.startswith(("http://", "https://")) else None
    items = verify.get("sample")
    if not host or not isinstance(items, list):
        return
    try:
        env = CollectionEnvelope(
            task_id=str(uuid.uuid4()), stage="action", target=host,
            collected_at=datetime.now(timezone.utc),
            payload={"source": "extract", "count": verify.get("count"), "items": items},
            client_meta=ClientMeta(url=page[:300], ua=""), op_id=op, client_id=str(data.get("cid") or ""),
        )
    except ValidationError as e:
        logger.info("[pipe] extract 결과 저장 건너뜀 op=%s: %s", op, e.errors()[0].get("msg"))
        return
    await repo.upsert(env, status="stored")
    logger.info("[pipe] extract 결과 저장 op=%s host=%s items=%d", op, host, len(items))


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
        got = BLOBS.get(blob_id, op)
        SESSIONS.set_result(op, {
            "action": "fetch_image",
            # size: 조립된 바이트 수(단일 POST /agent/blob 경로와 같은 모양).
            "verify": {"ok": True, "blob_id": blob_id, "content_type": content_type,
                       "size": len(got[0]) if got else 0},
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
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_BLOB_BYTES:  # 본문을 읽기 전에 거절
        raise HTTPException(status_code=413, detail="블롭 용량 초과")
    body = await request.body()
    if len(body) > MAX_BLOB_BYTES:
        raise HTTPException(status_code=413, detail="블롭 용량 초과")
    content_type = request.headers.get("content-type", "application/octet-stream")
    blob_id = BLOBS.put(op, body, content_type)
    if blob_id is None:
        raise HTTPException(status_code=507, detail="블롭 보관 용량 초과 — 잠시 후 다시 시도")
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
    return _safe_blob_response(data, content_type)


# 브라우저가 이 서버 출처에서 그대로 열어도 스크립트가 돌 수 없는 래스터 이미지 형식만 inline.
_INLINE_BLOB_TYPES = frozenset({
    "image/png", "image/jpeg", "image/gif", "image/webp", "image/avif", "image/bmp",
})


def _safe_blob_response(data: bytes, content_type: str) -> Response:
    """업로드 측(공개·무인증)이 정한 content-type 을 그대로 믿지 않는다.

    `text/html`·`image/svg+xml` 블롭을 관리 UI 와 같은 출처에서 inline 으로 내주면 저장형
    XSS 가 된다(관리 토큰이 같은 출처 localStorage 에 있음). 래스터 이미지만 inline,
    나머지는 octet-stream 첨부로 내리고, 어느 쪽이든 nosniff + CSP sandbox 를 건다.
    """
    mime = (content_type or "").split(";", 1)[0].strip().lower()
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self' data:",
        "Cache-Control": "no-store",
    }
    if mime in _INLINE_BLOB_TYPES:
        return Response(content=data, media_type=mime, headers=headers)
    headers["Content-Disposition"] = 'attachment; filename="blob.bin"'
    return Response(content=data, media_type="application/octet-stream", headers=headers)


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
