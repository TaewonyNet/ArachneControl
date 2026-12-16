# pyright: reportCallInDefaultInitializer=false, reportUnknownVariableType=false, reportUnknownMemberType=false, reportUnknownArgumentType=false, reportExplicitAny=false, reportAny=false
"""Phase 1 — Identity API: operator 발급·loader·register·profile."""
from __future__ import annotations

import json
import re
import textwrap
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from arachne.api.deps import CollectionRepo, get_repo, require_admin
from arachne.config import settings
from arachne.domain.commands import CollectCmd, parse_command
from arachne.domain.schemas import ClientProfile, SafeId

router = APIRouter()

# 빌드된 v2 인터프리터 산출물 경로(dev/CI 빌드 → 체크인, 서버 정적 서빙)
_LOADER_V2_PATH = Path(__file__).resolve().parents[2] / "client" / "loader.v2.js"
# IIFE 산출물 — 인라인 북마크릿에 통째로 임베딩(D-csp-script-src, <script src> 없이 실행).
_LOADER_V2_IIFE_PATH = Path(__file__).resolve().parents[2] / "client" / "loader.v2.iife.js"

# op 토큰 허용 형식(서버 발급 `op_<hex>` 또는 폴백 'unknown'). loader.js 본문에
# 보간되므로 화이트리스트 미일치 시 'unknown'으로 강제 — 반사형 JS 인젝션 차단.
_OP_RE = re.compile(r"^op_[a-f0-9]{1,64}$")


def _safe_op(op: str) -> str:
    return op if _OP_RE.match(op or "") else "unknown"

# ---------------------------------------------------------------------------
# 요청/응답 스키마
# ---------------------------------------------------------------------------

class OperatorCreateRequest(BaseModel):
    label: str | None = None


class OperatorCreateResponse(BaseModel):
    op_id: str
    bookmarklet: str
    bookmarklet_inline: str


class RegisterRequest(BaseModel):
    op_id: SafeId
    client_id: SafeId
    client_meta: dict[str, Any] = {}


# ---------------------------------------------------------------------------
# 헬퍼
# ---------------------------------------------------------------------------

def _build_bookmarklet(op_id: str, server_origin: str) -> str:
    """op_id 가 박힌 개인 북마크릿 JS 문자열을 반환한다(v2 인터프리터 로드).

    북마크릿은 영구 불변 — `loader.v2.js`만 로드하고, 이후 수집 로직은 전부
    서버 커맨드가 제어한다(북마크릿 업데이트 불필요).
    """
    # 단일행 javascript: URL. 로더 코드 자체가 script-src에 막혀 한 줄도 못 실행되는
    # 경우(D-csp-script-src)는 로더 스스로 알릴 수 없으므로, 북마크릿 바깥(CSP 무관하게
    # 실행되는 특권 컨텍스트)에서 워치독으로 감시 — window.__arachneV2Loaded가 일정 시간
    # 안에 안 서면 alert로 사용자에게 알리고 인라인형을 안내한다.
    code = (
        f"javascript:(function(){{"
        f"var s=document.createElement('script');"
        f"s.src='{server_origin}/agent/loader.v2.js?op={op_id}';"
        f"document.body.appendChild(s);"
        f"setTimeout(function(){{"
        f"if(window.__arachneV2Loaded!==true){{"
        f"alert('Arachne 로더 연결 실패 — 이 사이트가 외부 스크립트를 막고 있을 수 있습니다"
        f"(CSP script-src). \"CSP 우회형\" 북마크릿을 대신 시도해보세요.');"
        f"}}"
        f"}},4000);"
        f"}})();"
    )
    return code


def _build_bookmarklet_inline(op_id: str, server_origin: str) -> str:
    """op_id·서버오리진이 박힌 '인라인' 북마크릿 — 로더 전체(IIFE)를 본문에 직접 실행.

    D-csp-script-src 대응: 대상 사이트 `script-src`가 외부 `<script src>` 자체를 막을 때
    (도메인 화이트리스트·nonce/hash 기반 CSP) 쓴다. 북마크릿(`javascript:` 실행) 자체는
    CSP 검사 대상이 아니므로, loader.v2.js를 `<script src>`로 "불러오는" 대신 본문에
    통째로 심어 실행하면 script-src를 그냥 우회한다(실측: github.com CSP로 확인, D-csp-script-src).
    트레이드오프: 로더 로직이 바뀌면 이 북마크릿은 재발급·재등록 필요(단문형처럼 서버만
    갱신해선 안 됨 — `resolveScriptMeta()`가 `<script src>`를 아예 안 거치기 때문).
    """
    if not _LOADER_V2_IIFE_PATH.exists():
        raise HTTPException(
            status_code=503,
            detail="loader.v2.iife.js 미빌드 — scripts/build_client.sh 실행 필요",
        )
    iife = _LOADER_V2_IIFE_PATH.read_text(encoding="utf-8")
    meta = json.dumps({"origin": server_origin, "op": op_id})
    return f"javascript:window.__ARACHNE_INLINE__={meta};{iife}void 0;"


def _build_loader_js(op_id: str, server_origin: str) -> str:
    """op·서버오리진이 주입된 loader.js 번들을 생성한다."""
    # op 폴백 순서: URL ?op= → localStorage → 신규생성 (도메인별 한계 명시)
    return textwrap.dedent(f"""\
        /* Arachne Loader — op={op_id} server={server_origin} */
        (function() {{
            var SERVER = '{server_origin}';
            // op 확보: 주입값 → localStorage → 신규생성(도메인별 폴백)
            var op = '{op_id}';
            if (!op || op === 'unknown') {{
                op = localStorage.getItem('arachne_op') || '';
            }}
            if (!op) {{
                var rb = crypto.getRandomValues(new Uint8Array(12));
                op = 'op_' + Array.from(rb).map(function(b){{return b.toString(16).padStart(2,'0');}}).join('');
                localStorage.setItem('arachne_op', op);
            }}
            // client_id 확보(GA식 익명 랜덤, 도메인별)
            var cid = localStorage.getItem('arachne_cid') || '';
            if (!cid) {{
                var r = crypto.getRandomValues(new Uint8Array(8));
                cid = 'c_' + Array.from(r).map(function(b){{return b.toString(16).padStart(2,'0');}}).join('') + '.' + Date.now();
                localStorage.setItem('arachne_cid', cid);
            }}
            // register
            fetch(SERVER + '/agent/register', {{
                method: 'POST',
                headers: {{'Content-Type': 'application/json'}},
                body: JSON.stringify({{
                    op_id: op,
                    client_id: cid,
                    client_meta: {{ua: navigator.userAgent, lang: navigator.language, tz: Intl.DateTimeFormat().resolvedOptions().timeZone}}
                }})
            }}).then(function(r) {{ return r.json(); }}).then(function(profile) {{
                // payload 요청
                return fetch(SERVER + '/agent/payload?target=' + encodeURIComponent(window.location.hostname));
            }}).then(function(r) {{
                if (!r.ok) {{ console.warn('[Arachne] payload 없음 target=' + window.location.hostname); return null; }}
                return r.json();
            }}).then(function(task) {{
                if (!task) return;
                // sendData 헬퍼
                function sendData(stage, payload) {{
                    var env = {{
                        task_id: task.task_id,
                        stage: stage,
                        target: window.location.hostname,
                        collected_at: new Date().toISOString(),
                        payload: payload || {{}},
                        client_meta: {{url: window.location.href, ua: navigator.userAgent}},
                        op_id: op,
                        client_id: cid
                    }};
                    return fetch(SERVER + (task.collect_endpoint || '/api/v1/collect'), {{
                        method: 'PUT',
                        headers: {{'Content-Type': 'application/json'}},
                        body: JSON.stringify(env)
                    }}).catch(function(e) {{
                        // GET 폴백
                        var img = new Image();
                        img.src = SERVER + '/api/v1/collect.json?envelope=' + encodeURIComponent(JSON.stringify(env));
                    }});
                }}
                // actions 실행
                var actionResults = [];
                var actions = task.actions || [];
                var i = 0;
                function nextAction() {{
                    if (i >= actions.length) {{
                        sendData('action', {{actions: actionResults}}).then(function() {{
                            // script 실행
                            var scriptPayload = {{}};
                            try {{
                                var fn = new Function('return (async () => {{ ' + (task.script || '') + ' }})()');
                                fn().then(function(res) {{
                                    sendData('script', res || {{}});
                                }}).catch(function(e) {{
                                    sendData('script', {{error: e.message}});
                                }});
                            }} catch(e) {{
                                sendData('script', {{error: e.message}});
                            }}
                        }});
                        return;
                    }}
                    var action = actions[i++];
                    try {{
                        if (action.type === 'scroll') {{
                            window.scrollTo(0, document.body.scrollHeight);
                        }} else if (action.type === 'click' && action.selector) {{
                            var el = document.querySelector(action.selector);
                            if (el) el.click();
                        }}
                        actionResults.push({{type: action.type, status: 'ok'}});
                    }} catch(e) {{
                        actionResults.push({{type: action.type, status: 'error', error: e.message}});
                    }}
                    nextAction();
                }}
                nextAction();
            }}).catch(function(e) {{
                console.error('[Arachne] Loader error', e);
            }});
        }})();
    """)


# ---------------------------------------------------------------------------
# 라우트
# ---------------------------------------------------------------------------

def _server_origin(request: Request) -> str:
    public = getattr(request.app.state, "base_url", None)
    if public:
        return public.rstrip("/")
    return str(request.base_url).rstrip("/")


@router.post("/agent/operators", response_model=OperatorCreateResponse,
             dependencies=[Depends(require_admin)])
async def create_operator(
    request: Request,
    body: OperatorCreateRequest = OperatorCreateRequest(),
    repo: CollectionRepo = Depends(get_repo),
) -> OperatorCreateResponse:
    """POST /agent/operators — op_id 발급 및 북마크릿 반환."""
    op_id = await repo.issue_operator(label=body.label)
    origin = _server_origin(request)
    bookmarklet = _build_bookmarklet(op_id, origin)
    bookmarklet_inline = _build_bookmarklet_inline(op_id, origin)
    return OperatorCreateResponse(op_id=op_id, bookmarklet=bookmarklet, bookmarklet_inline=bookmarklet_inline)


@router.get("/agent/operators", dependencies=[Depends(require_admin)])
async def list_operators(
    request: Request,
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """GET /agent/operators — 운영중인 북마크릿(운영자) 목록 + 각자 북마크릿 코드."""
    origin = _server_origin(request)
    ops = await repo.list_operators()
    for o in ops:
        o["bookmarklet"] = _build_bookmarklet(o["op_id"], origin)
        o["bookmarklet_inline"] = _build_bookmarklet_inline(o["op_id"], origin)
    return {"operators": ops}


@router.get("/agent/loader.js")
async def get_loader_js(
    request: Request,
    op: str = Query(default="unknown", description="operator token"),
    repo: CollectionRepo = Depends(get_repo),
) -> Response:
    """GET /agent/loader.js?op= — 실행기 번들 반환. 미등록 op도 200(lazy)."""
    # 미등록 op도 거부하지 않음(register 시 lazy 생성). 폴백 op는 loader에서 생성.
    # op는 JS 본문에 보간되므로 화이트리스트 정규화(인젝션 차단).
    js = _build_loader_js(op_id=_safe_op(op), server_origin=_server_origin(request))
    return Response(
        content=js, media_type="application/javascript",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@router.get("/agent/loader.v2.js")
async def get_loader_v2_js(
    op: str = Query(default="", description="operator token (클라가 자기 src에서 파싱)"),
) -> Response:
    """GET /agent/loader.v2.js?op= — 빌드된 커맨드 인터프리터 정적 서빙(specs/16).

    v2 설계: 서버는 op를 템플릿 주입하지 않는다. 인터프리터가 자기 <script src>의
    ?op= 를 파싱한다. 따라서 산출물을 그대로 반환(서버만 바꾸면 전 클라 갱신).
    """
    if not _LOADER_V2_PATH.exists():
        raise HTTPException(
            status_code=503,
            detail="loader.v2.js 미빌드 — scripts/build_client.sh 실행 필요",
        )
    return Response(
        content=_LOADER_V2_PATH.read_text(encoding="utf-8"),
        media_type="application/javascript",
        # 캐시 금지 — 북마크릿의 <script src>는 op가 같으면 URL이 재빌드 후에도 동일해,
        # 캐싱되면 재클릭해도 구 버전이 계속 로드되는 문제(실측: fetch_image 개발 중 재현).
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@router.get("/agent/commands.js")
async def get_commands_js(
    op: str = Query(..., description="operator token"),
    target: str = Query(..., description="대상 호스트네임"),
    repo: CollectionRepo = Depends(get_repo),
) -> Response:
    """GET /agent/commands.js?op=&target= — 서버 검증 커맨드 시퀀스(CORS-free).

    타깃 설정(런타임 등록 `targets` 우선 → 없으면 `settings.TARGETS[target]`)의 collect를
    타입 커맨드로 발행한다. 발행 전 Pydantic 검증 → 잘못된 커맨드는 발행 불가(specs/16 §3).
    클라 인터프리터가 `window._aaq.push()` 로 받아 dispatch.
    """
    # op 규칙(1:1) 최우선(specs/17) → 런타임 사이트 등록 → 정적 settings.TARGETS
    cfg: dict[str, Any] | None = await repo.get_op_rule(op)
    if cfg is None:
        cfg = await repo.get_target(target)
    if cfg is None:
        targets = settings.TARGETS if isinstance(settings.TARGETS, dict) else {}
        cfg = targets.get(target)
    commands: list[dict[str, Any]] = []
    if isinstance(cfg, dict):
        collect_spec = cfg.get("collect")
        if isinstance(collect_spec, dict) and "selector" in collect_spec:
            cmd = CollectCmd(
                cmd="collect",
                selector=str(collect_spec["selector"]),
                fields=[str(f) for f in collect_spec.get("fields", [])],
            )
            data = cmd.model_dump()
            parse_command(data)  # 발행 전 검증(drift·오발행 차단)
            commands.append(data)

    lines = ["window._aaq = window._aaq || [];"]
    for c in commands:
        lines.append(f"window._aaq.push({json.dumps(c, ensure_ascii=False)});")
    js = "\n".join(lines) + "\n"
    return Response(content=js, media_type="application/javascript")


class OperatorRenameRequest(BaseModel):
    label: str


@router.patch("/agent/operators/{op_id}", dependencies=[Depends(require_admin)])
async def rename_operator_ep(
    op_id: str,
    body: OperatorRenameRequest,
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """PATCH /agent/operators/{op} — 북마크릿 라벨 수정."""
    ok = await repo.rename_operator(op_id, body.label)
    if not ok:
        raise HTTPException(status_code=404, detail="operator 없음")
    return {"op_id": op_id, "label": body.label}


@router.delete("/agent/operators/{op_id}", dependencies=[Depends(require_admin)])
async def delete_operator_ep(
    op_id: str,
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """DELETE /agent/operators/{op} — 북마크릿 삭제(수집 데이터·레시피는 보존)."""
    return {"op_id": op_id, "removed": await repo.delete_operator(op_id)}


@router.post("/agent/register", response_model=ClientProfile)
async def register_client(
    body: RegisterRequest,
    repo: CollectionRepo = Depends(get_repo),
) -> ClientProfile:
    """POST /agent/register — op lazy 등록 + client upsert."""
    # op_id lazy 등록 (미등록이어도 거부하지 않음)
    await repo.upsert_operator(body.op_id)
    # client upsert (seen_count++)
    profile = await repo.upsert_client(
        op_id=body.op_id,
        client_id=body.client_id,
        meta=body.client_meta,
    )
    return profile


@router.get("/agent/profile")
async def get_profile(
    op: str = Query(..., description="operator token"),
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """GET /agent/profile?op= — 주체 단위 집계 프로필. 미등록 op는 404."""
    profile = await repo.profile_by_op(op)
    if profile is None:
        raise HTTPException(status_code=404, detail="Operator not found")
    return profile


@router.get("/agent/install.html", response_class=HTMLResponse)
async def install_page() -> HTMLResponse:
    """GET /agent/install.html — 최소 설치 안내 정적 페이지."""
    html = textwrap.dedent("""\
        <!DOCTYPE html>
        <html lang="ko">
        <head><meta charset="UTF-8"><title>Arachne Install</title></head>
        <body>
        <h1>Arachne 설치</h1>
        <p>POST /agent/operators 로 op_id를 발급받아 개인 북마크릿을 생성하세요.</p>
        </body>
        </html>
    """)
    return HTMLResponse(content=html)
