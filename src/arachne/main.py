# pyright: reportUnusedParameter=false, reportUnusedCallResult=false
import logging
import asyncio
import secrets
from contextlib import asynccontextmanager, AsyncExitStack
from typing import Any
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from arachne import __version__
from arachne.config import settings
from arachne.adapters.store.db import init_db
from arachne.adapters.rate_limit import RateLimitMiddleware
from arachne.api.deps import (
    effective_admin_token,
    get_queue,
    get_repo,
    get_telemetry,
    require_admin,
)
from arachne.api.v1.command import router as command_router
from arachne.api.v1.collect import router as collect_router
from arachne.api.v1.status import router as status_router
from arachne.api.v1.metrics import router as metrics_router
from arachne.api.v1.identity import router as identity_router
from arachne.api.v1.admin import router as admin_router
from arachne.api.v1.calibrate import router as calibrate_router
from arachne.api.v1.tutorial import router as tutorial_router
from arachne.api.v1.ui import router as ui_router
from arachne.adapters.log_buffer import LOG_BUFFER
from arachne.adapters.mcp.host_gate import allowed_hostnames, host_allowed
from arachne.adapters.mcp.server import build_mcp_app, is_mcp_available, mcp_unavailable_reason
from fastapi.responses import JSONResponse


# MCP 서버 인스턴스는 lifespan 기동마다 새로 만든다(★ 아래 게이트 클래스 docstring 참조) —
# 그래서 정적 마운트 지점이 매 요청 이 dict를 통해 "현재" 서버/ASGI 핸들을 조회한다.
_MCP_STATE: dict[str, Any] = {"server": None, "asgi": None}


def _mcp_request_authorized(scope: Any) -> bool:
    """`/mcp`도 관리 표면이다 — 관리 API와 같은 토큰(effective_admin_token)으로 보호.

    MCP 클라이언트는 헤더를 붙일 수 있으므로 `Authorization: Bearer <token>` 또는
    `X-Admin-Token` 헤더만 받는다(쿼리 `?token=`은 프록시/접근 로그에 남아 MCP에선 불허).
    무인증 모드(ARACHNE_DISABLE_AUTH=1, 명시 토큰 없음)면 통과.
    """
    expected = effective_admin_token()
    if expected is None:
        return True
    headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
    provided = headers.get("x-admin-token", "")
    auth = headers.get("authorization", "")
    if not provided and auth[:7].lower() == "bearer ":
        provided = auth[7:].strip()
    return secrets.compare_digest(provided.encode(), expected.encode())


def _mcp_host_allowed(scope: Any) -> bool:
    """DNS-rebinding 방어: Host(그리고 있으면 Origin)가 이 서버의 알려진 주소여야 한다."""
    headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
    allowed = allowed_hostnames((settings.PUBLIC_URL, getattr(app.state, "base_url", None)))
    return host_allowed(headers, allowed)


class _MCPGateMiddleware:
    """마운트된 MCP 서브앱 앞단 ASGI 게이트.

    두 가지를 요청마다 동적으로 재확인한다:
    1) `settings.ENABLE_MCP` — 라우트 마운트는 앱 구성 시 1회 고정되지만(FastAPI/Starlette
       제약), 활성화 여부는 매 호출마다 다시 읽는다 — 그래야 같은 프로세스에서 이후 설정이
       바뀌어도(테스트 스위트가 여러 설정으로 앱을 재구성하는 경우 등) 조용히 무시되지 않는다.
    2) `_MCP_STATE`의 "현재" 서버 ASGI 핸들 — `StreamableHTTPSessionManager.run()`은
       **인스턴스당 평생 1회만** 호출 가능하다(mcp SDK 제약). `app`은 프로세스 내 모듈
       싱글톤이라 lifespan이 여러 번(테스트가 각자 uvicorn을 껐다 켬) 돌 수 있으므로,
       `FastMCP` 인스턴스를 앱 구성 시 1회만 만들면 두 번째 lifespan 기동에서
       "can only be called once" 로 죽는다. 그래서 실제 서버 객체는 **lifespan 기동마다
       새로 생성**(`build_mcp_server()`)하고, 이 게이트는 고정 참조 대신 dict를 통해
       "지금 살아있는" 인스턴스를 매 요청 조회한다.
    """

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] == "http" and not settings.ENABLE_MCP:
            response = JSONResponse({"detail": "MCP 비활성(ENABLE_MCP=1 필요)"}, status_code=404)
            await response(scope, receive, send)
            return
        if scope["type"] == "http" and not _mcp_host_allowed(scope):
            response = JSONResponse({"detail": "Invalid Host header"}, status_code=421)
            await response(scope, receive, send)
            return
        if scope["type"] == "http" and not _mcp_request_authorized(scope):
            response = JSONResponse(
                {"detail": "관리 토큰이 필요합니다(Authorization: Bearer <ADMIN_TOKEN>)"},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        asgi = _MCP_STATE.get("asgi")
        if asgi is None:
            response = JSONResponse(
                {"detail": "MCP 서버 미기동(mcp SDK 미설치 또는 초기화 실패)"}, status_code=404
            )
            await response(scope, receive, send)
            return
        await asgi(scope, receive, send)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("arachne")
# WebUI 로그 확인용 인메모리 버퍼를 arachne 로거에 부착
# (effective level이 외부 설정으로 올라가도 INFO 로그가 버퍼에 남도록 명시)
logger.setLevel(logging.INFO)
LOG_BUFFER.setLevel(logging.INFO)
logger.addHandler(LOG_BUFFER)

# ★ 워커 유휴 신호(D-worker-safe-cancel) — 아래 두 백그라운드 태스크가 지금 DB 작업
# 중(run_in_executor로 sqlite 스레드에 넘어간 상태)인지 추적한다. `asyncio.Task.cancel()`은
# 이미 시작된 concurrent.futures 작업을 멈추지 못하고(스레드는 계속 실행), lifespan
# shutdown 시 그 상태에서 무리하게 태스크를 취소하면 `asyncio.Runner.close()`의
# `_cancel_all_tasks()`(★ `asyncio.shield()`로도 못 막음 — 루프 전체를 훑어 강제취소)가
# 이벤트루프/커넥션을 정리하는 동안 스레드가 여전히 같은 sqlite3 커넥션을 쓰고 있어
# C레벨 레이스로 세그폴트한다(실측: 반복 PUT 직후 즉시 TestClient 종료로 재현·확인).
# 그래서 "안전한 지점"(큐 대기 중)에서만 취소되도록, 셧다운 쪽이 유휴 상태를 기다린 뒤에만
# cancel()한다.
# `asyncio.Event`는 생성 시점의 이벤트 루프에 묶인다(sqlite `_queue`/`_repo` 싱글톤·postgres
# 커넥션 풀과 동일한 함정) — 그래서 모듈 전역으로 한 번만 만들지 않고, lifespan 기동마다
# 새로 만든다(아래 `lifespan()` 시작부, `global`로 재바인딩).
_queue_worker_idle: asyncio.Event | None = None
_retention_worker_idle: asyncio.Event | None = None


async def background_queue_worker() -> None:
    assert _queue_worker_idle is not None, "lifespan이 태스크 생성 전에 반드시 초기화한다"
    idle = _queue_worker_idle
    queue = get_queue()
    repo = get_repo()
    telemetry = get_telemetry()
    logger.info("Background queue worker started")
    while True:
        try:
            envelope = await queue.consume()  # 취소해도 안전한 지점(사용자 sqlite 스레드 없음)
        except asyncio.CancelledError:
            logger.info("Background queue worker cancelled")
            break
        idle.clear()
        try:
            logger.info(f"Consumed envelope for task_id: {envelope.task_id}, stage: {envelope.stage}")
            # 유계 재시도: 일시 DB 오류로 데이터 유실 방지. 실패해도 status=received로
            # 남아 재처리 가능(write-ahead, D-10).
            stored = False
            for attempt in range(3):
                try:
                    await repo.upsert(envelope, status="stored")
                    telemetry.increment("stored")
                    stored = True
                    break
                except Exception as e:
                    logger.error("store 실패(시도 %d/3) task=%s: %s", attempt + 1, envelope.task_id, e)
                    await asyncio.sleep(0.5 * (attempt + 1))
            if not stored:
                telemetry.increment("errors")
                logger.error("store 최종 실패 task=%s — received 상태 유지(재처리 대상)", envelope.task_id)
        except Exception as e:
            logger.error(f"Error in background queue worker: {e}")
            telemetry.increment("errors")
        finally:
            idle.set()

_RETENTION_SWEEP_INTERVAL_S = 24 * 60 * 60  # 1일


async def _wait_worker_idle(idle_event: asyncio.Event, *, label: str, timeout: float = 5.0) -> None:
    """워커가 DB 작업을 마치고 안전한 지점(대기)으로 돌아올 때까지 대기 후 반환.
    타임아웃 시 위험을 인지한 채 진행(드문 경로 — 위 `_queue_worker_idle` 주석 참조)."""
    try:
        await asyncio.wait_for(idle_event.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        logger.warning("%s가 %.0fs 내 DB 작업을 못 끝냄 — 강제 취소 진행(세그폴트 위험 감수)", label, timeout)


async def background_retention_worker() -> None:
    """RETENTION_DAYS>0일 때 기동 즉시 1회 + 이후 매일 오래된 수집 데이터를 정리한다
    (specs/08 §3, PII/보존정책). 기본(RETENTION_DAYS=0)은 무제한 보존이라 이 태스크가
    시작되지 않는다(lifespan에서 opt-in 시에만 생성)."""
    assert _retention_worker_idle is not None, "lifespan이 태스크 생성 전에 반드시 초기화한다"
    idle = _retention_worker_idle
    repo = get_repo()
    while True:
        idle.clear()
        try:
            # background_queue_worker와 동일한 이유(위 `_queue_worker_idle` 주석 참조)로
            # DB 작업 구간을 idle 이벤트로 감싼다(cancel()이 이 구간을 직접 끊지 않게 유도).
            purged = await repo.purge_older_than(settings.RETENTION_DAYS)
            if purged:
                logger.info("보존정책: %d일 경과 수집 데이터 %d건 정리", settings.RETENTION_DAYS, purged)
        except Exception as e:
            logger.error("보존정책 정리 실패: %s", e)
        finally:
            idle.set()
        try:
            await asyncio.sleep(_RETENTION_SWEEP_INTERVAL_S)  # 취소해도 안전한 지점
        except asyncio.CancelledError:
            logger.info("Background retention worker cancelled")
            break


@asynccontextmanager
async def lifespan(app: FastAPI):
    # asyncio.Event는 생성 시점의 이벤트 루프에 묶인다 — 매 기동(여러 TestClient(app)가
    # 각자 새 루프를 만드는 테스트 환경 포함)마다 새로 만든다(위 `_queue_worker_idle` 주석).
    global _queue_worker_idle, _retention_worker_idle
    _queue_worker_idle = asyncio.Event()
    _queue_worker_idle.set()
    _retention_worker_idle = asyncio.Event()
    _retention_worker_idle.set()
    # Run DB initialization on startup
    await init_db(settings.DB_URL)
    from arachne.adapters.tunnel import TunnelManager
    _tok = effective_admin_token()
    if _tok is None:
        logger.warning("⚠ 관리 인증 비활성(ARACHNE_DISABLE_AUTH) — 외부 노출 금지")

    # 공개 URL 확보 (specs/21_tunnel.md)
    _tunnel = TunnelManager()
    tunnel_task: asyncio.Task[None] | None = None

    # 즉시 상태 초기화 (블로킹 없음).
    # 우선순위: PUBLIC_URL(정적 지정) > ENABLE_TUNNEL(임시 터널 opt-in, DISABLE_TUNNEL 미설정 시)
    #           > 로컬 전용(기본). DISABLE_TUNNEL은 kill-switch(ENABLE_TUNNEL보다 우선).
    if settings.PUBLIC_URL:
        if settings.DISABLE_TUNNEL or settings.ENABLE_TUNNEL:
            logger.warning("PUBLIC_URL 설정됨 — ENABLE/DISABLE_TUNNEL 무시(정적 URL 우선).")
        app.state.base_url = settings.PUBLIC_URL
        app.state.tunnel_mode = "static"
        logger.info("🌐 공개 URL(사용자 지정): %s", settings.PUBLIC_URL)
    elif settings.ENABLE_TUNNEL and not settings.DISABLE_TUNNEL:
        app.state.base_url = None
        app.state.tunnel_mode = "pending"
        logger.info("서버 ready. cloudflared 임시 터널 연결 백그라운드 진행 중…")
        # 운영 주의: quick tunnel은 임시(테스트/HTTPS 구성)용.
        logger.warning(
            "⚠ cloudflared quick tunnel은 임시(테스트·HTTPS 구성)용 — 재시작마다 URL 변경. "
            "정상 서비스는 고정 HTTPS 인증서 + 인바운드(PUBLIC_URL 또는 리버스 프록시) 필요."
        )
        tunnel_task = asyncio.create_task(
            _tunnel.start_background(app.state, settings.ARACHNE_PORT, settings.TUNNEL_WAIT_SECS)
        )
    else:
        app.state.base_url = None
        app.state.tunnel_mode = "disabled"
        if settings.DISABLE_TUNNEL and settings.ENABLE_TUNNEL:
            logger.info("터널 비활성(DISABLE_TUNNEL kill-switch가 ENABLE_TUNNEL보다 우선) — 로컬 전용.")
        else:
            logger.info("터널 미사용(기본) — 로컬 전용. 임시 공개 HTTPS는 ENABLE_TUNNEL=1.")

    if _tok is not None:
        ui_base = app.state.base_url or f"http://127.0.0.1:{settings.ARACHNE_PORT}"
        # 토큰은 콘솔(stdout)에만 출력 — LOG_BUFFER(→ /admin/logs)로 새지 않도록 logger 미사용.
        # (Jupyter식 기동 배너. 토큰이 인메모리 로그/감사 로그에 평문 잔존하면 회수 위험.)
        if settings.ENABLE_UI:
            print(f"🔑 Arachne WebUI:  {ui_base}/ui?token={_tok}", flush=True)
        else:
            # 헤드리스 — 관리 API·MCP 는 이 토큰을 X-Admin-Token / Authorization: Bearer 로 쓴다.
            print(f"🔑 Arachne 관리 토큰(WebUI 꺼짐 — API·MCP 용): {_tok}", flush=True)
        print("   (토큰 고정: ADMIN_TOKEN env. 무인증: ARACHNE_DISABLE_AUTH=1)", flush=True)

    # 큐/리포 싱글톤을 현재 이벤트 루프에 새로 바인딩한다.
    # asyncio.Queue는 생성 시점의 루프에 묶이므로, 여러 TestClient(app)가
    # 각자 새 루프를 만들 때 이전(닫힌) 루프의 큐를 재사용하면 워커가 hang한다.
    # lifespan이 큐 수명을 소유하게 하여 매 기동마다 깨끗한 큐를 보장한다.
    import arachne.api.deps as deps
    deps._queue = None
    deps._repo = None
    # 기동 복구(무손실, §4.3-3): 재시작/크래시로 인메모리 큐가 휘발하면 write-ahead로
    # DB에 남은 status='received' 레코드가 영구 정체된다. 기동 시 자동으로 stored 전이시켜
    # "무손실"이 수동 개입 없이 성립하게 한다.
    _recover_repo = deps.get_repo()
    try:
        _recovered = await _recover_repo.reprocess_received()
        if _recovered:
            deps.get_telemetry().increment("stored", _recovered)
            logger.info("기동 복구: received %d건 → stored", _recovered)
    except Exception as e:
        logger.error("기동 복구(reprocess) 실패: %s", e)
    # Start the background worker task
    worker_task = asyncio.create_task(background_queue_worker())
    # 보존정책(opt-in, RETENTION_DAYS>0일 때만 태스크 생성 — 기본은 태스크 자체가 없음).
    retention_task: asyncio.Task[None] | None = None
    if settings.RETENTION_DAYS > 0:
        retention_task = asyncio.create_task(background_retention_worker())
    # MCP 서버는 lifespan 기동마다 새 인스턴스를 만든다(`_MCP_STATE` 게이트 클래스 docstring
    # §2 참조 — session_manager는 인스턴스당 평생 1회만 run() 가능해서 모듈 싱글톤으로 두면
    # 두 번째 기동에서 죽는다). 세션 매니저는 마운트된 서브앱이 아니라 부모(우리) lifespan에서
    # 직접 관리해야 한다 — Starlette는 mount()된 서브앱의 자체 lifespan을 자동 체이닝하지
    # 않는다(mcp SDK 문서 권고 패턴: `async with session_manager.run():`을 호스트 앱
    # lifespan 안에서 진입).
    async with AsyncExitStack() as mcp_stack:
        built = build_mcp_app()
        if built is not None:
            mcp_server, mcp_asgi = built
            _MCP_STATE["server"] = mcp_server
            _MCP_STATE["asgi"] = mcp_asgi
            await mcp_stack.enter_async_context(mcp_server.session_manager.run())
        elif settings.ENABLE_MCP:
            logger.warning("ENABLE_MCP=1 이지만 MCP를 켜지 못함: %s", mcp_unavailable_reason())
        yield
        _MCP_STATE["server"] = None
        _MCP_STATE["asgi"] = None
    # Cancel the background worker task on shutdown — 단, DB 작업이 끝난 "안전한 지점"까지
    # 기다렸다가 취소한다(위 `_queue_worker_idle` 주석 — 세그폴트 실측 후 수정).
    await _wait_worker_idle(_queue_worker_idle, label="queue worker")
    worker_task.cancel()
    try:
        await worker_task
    except asyncio.CancelledError:
        pass
    if retention_task:
        await _wait_worker_idle(_retention_worker_idle, label="retention worker")
        retention_task.cancel()
        try:
            await retention_task
        except asyncio.CancelledError:
            pass

    if tunnel_task:
        tunnel_task.cancel()
        try:
            await tunnel_task
        except asyncio.CancelledError:
            pass
    await _tunnel.stop()

app = FastAPI(
    title="Arachne Control Server",
    description="Browser-session based dynamic control data collection system API",
    version=__version__,
    lifespan=lifespan,
)

# Setup CORS Origins
allow_origins: list[str] = []
if isinstance(settings.ALLOW_ORIGINS, str):
    allow_origins = [settings.ALLOW_ORIGINS]
else:
    allow_origins = settings.ALLOW_ORIGINS

app.add_middleware(
    CORSMiddleware,  # type: ignore
    allow_origins=allow_origins,
    # D-cors: 쿠키 미사용(인증=op 토큰) → credentials=False. origins=["*"]와 공존 가능.
    # (credentials=True + "*"는 브라우저가 거부하므로 금지)
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 공개 엔드포인트 rate-limit(specs/08 §7, P1 로드맵 해소). RATE_LIMIT_PER_MINUTE<=0 이면 비활성.
app.add_middleware(
    RateLimitMiddleware,  # type: ignore
    limit_per_minute=settings.RATE_LIMIT_PER_MINUTE if settings.RATE_LIMIT_ENABLED else 0,
    on_limited=lambda: get_telemetry().increment("rate_limited"),
)

# Register routers
app.include_router(command_router)
app.include_router(collect_router)
app.include_router(status_router)
app.include_router(metrics_router)
app.include_router(identity_router)
# 관리 WebUI/API는 require_admin 가드(ADMIN_TOKEN 설정 시에만 강제, 기본 무인증).
app.include_router(admin_router, dependencies=[Depends(require_admin)])
# 라이브 교정 파이프(개방 엔드포인트 포함 — 라우터 내부에서 개별 가드).
app.include_router(calibrate_router)
# 튜토리얼 샘플 페이지(공개 정적, 데이터 없음).
app.include_router(tutorial_router)
app.include_router(ui_router)  # 관리 WebUI 정적 파일(ENABLE_UI 로 켜고 끔, 인증 불필요 — 비밀 없음)

# MCP 서버 노출(specs/18 Phase6, D-mcp). 기본 OFF(ENABLE_MCP=1 명시 opt-in) — 단,
# 그 판단과 실제 서버 인스턴스는 **요청/lifespan 기동마다** 다시 확인·재생성한다
# (`_MCPGateMiddleware`·`_MCP_STATE`, 이유는 그 클래스 docstring 참조). 라우트 자체는
# mcp SDK가 설치돼 있으면 항상 정적으로 마운트해두고(실제 서버 부재/비활성 시 404),
# 미설치면 마운트 자체를 생략한다(기동 크래시 금지).
if is_mcp_available():
    app.mount("/mcp", _MCPGateMiddleware())
    logger.info("MCP 서버 코드 로드됨(/mcp) — 활성화는 요청 시점 ENABLE_MCP 설정을 따름(기본 OFF)")
else:
    logger.log(
        logging.WARNING if settings.ENABLE_MCP else logging.INFO,
        "/mcp 미마운트 — %s", mcp_unavailable_reason(),
    )

@app.get("/health", response_model=dict[str, str])
async def health_check() -> dict[str, str]:
    """Health check endpoint to verify system status."""
    logger.info("Health check endpoint called")
    return {"status": "ok"}
