# pyright: reportUnusedParameter=false, reportUnusedCallResult=false
import logging
import asyncio
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from arachne.config import settings
from arachne.adapters.store.db import init_db
from arachne.api.deps import get_queue, get_repo, get_telemetry, require_admin
from arachne.api.v1.command import router as command_router
from arachne.api.v1.collect import router as collect_router
from arachne.api.v1.status import router as status_router
from arachne.api.v1.identity import router as identity_router
from arachne.api.v1.admin import router as admin_router
from arachne.api.v1.calibrate import router as calibrate_router
from arachne.adapters.log_buffer import LOG_BUFFER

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

async def background_queue_worker() -> None:
    queue = get_queue()
    repo = get_repo()
    telemetry = get_telemetry()
    logger.info("Background queue worker started")
    while True:
        try:
            envelope = await queue.consume()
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
        except asyncio.CancelledError:
            logger.info("Background queue worker cancelled")
            break
        except Exception as e:
            logger.error(f"Error in background queue worker: {e}")
            telemetry.increment("errors")

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Run DB initialization on startup
    await init_db(settings.DB_URL)
    from arachne.api.deps import effective_admin_token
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
        ui_base = app.state.base_url or "http://127.0.0.1:8000"
        # 토큰은 콘솔(stdout)에만 출력 — LOG_BUFFER(→ /admin/logs)로 새지 않도록 logger 미사용.
        # (Jupyter식 기동 배너. 토큰이 인메모리 로그/감사 로그에 평문 잔존하면 회수 위험.)
        print(f"🔑 Arachne WebUI:  {ui_base}/ui?token={_tok}", flush=True)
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
    yield
    # Cancel the background worker task on shutdown
    worker_task.cancel()
    try:
        await worker_task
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
    version="0.0.1",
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

# Register routers
app.include_router(command_router)
app.include_router(collect_router)
app.include_router(status_router)
app.include_router(identity_router)
# 관리 WebUI/API는 require_admin 가드(ADMIN_TOKEN 설정 시에만 강제, 기본 무인증).
app.include_router(admin_router, dependencies=[Depends(require_admin)])
# 라이브 교정 파이프(개방 엔드포인트 포함 — 라우터 내부에서 개별 가드).
app.include_router(calibrate_router)

@app.get("/health", response_model=dict[str, str])
async def health_check() -> dict[str, str]:
    """Health check endpoint to verify system status."""
    logger.info("Health check endpoint called")
    return {"status": "ok"}
