import threading
import secrets
from fastapi import Header, HTTPException, Query, Request
from arachne.config import settings, Settings
from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository
from arachne.adapters.queue.memory_queue import InMemoryQueue


_GENERATED_ADMIN_TOKEN = secrets.token_urlsafe(24)

# 인증 면제 경로(무가드). WebUI 셸(HTML만, 데이터 없음)은 토큰 입력 화면 진입점이라
# 토큰 없이 열려야 한다. 데이터/관리 API는 전부 가드 대상.
_AUTH_EXEMPT_PATHS = frozenset({"/ui"})


def effective_admin_token() -> str | None:
    """검사 대상 토큰(단일 진실원). None이면 인증 비활성.

    우선순위(specs/08 §5, fail-secure):
      1. ADMIN_TOKEN 명시 설정 → 그 값(DISABLE_AUTH보다 우선 — 명시 토큰은 끄지 않는다).
      2. DISABLE_AUTH=1 → None(무인증, 명시 opt-out).
      3. 기본 → 기동 시 자동 생성 토큰(Jupyter식, secure-by-default).
    """
    if settings.ADMIN_TOKEN:
        return settings.ADMIN_TOKEN
    if settings.DISABLE_AUTH:
        return None
    return _GENERATED_ADMIN_TOKEN


def require_admin(
    request: Request,
    x_admin_token: str | None = Header(default=None),
    token: str | None = Query(default=None),
) -> None:
    # WebUI 셸은 무가드(토큰 입력 진입점). import-시점 monkeypatch 없이 정식 면제.
    if request.url.path.rstrip("/") in _AUTH_EXEMPT_PATHS:
        return
    expected = effective_admin_token()
    if expected is None:
        return
    provided = x_admin_token or token or ""
    # timing-safe 비교(토큰 길이/내용 미세 시간차 차단).
    if not secrets.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="관리 토큰이 필요합니다")

class TelemetryTracker:
    _lock: threading.Lock
    _metrics: dict[str, int]

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._metrics = {
            "published": 0,
            "received": 0,
            "stored": 0,
            "errors": 0,
            "queue_dropped": 0,   # 큐 포화로 드롭(write-ahead로 received 보존·reprocess 복구 대상)
        }

    def increment(self, name: str, amount: int = 1) -> None:
        with self._lock:
            if name in self._metrics:
                self._metrics[name] += amount

    def get_all(self) -> dict[str, int]:
        with self._lock:
            return dict(self._metrics)

telemetry = TelemetryTracker()

_repo: SqliteCollectionRepository | None = None
_queue: InMemoryQueue | None = None

def get_settings() -> Settings:
    return settings

def get_repo() -> SqliteCollectionRepository:
    global _repo
    if _repo is None:
        _repo = SqliteCollectionRepository(settings.DB_URL)
    elif _repo.db_url != settings.DB_URL:
        _repo = SqliteCollectionRepository(settings.DB_URL)
    return _repo

def get_queue() -> InMemoryQueue:
    global _queue
    if _queue is None:
        _queue = InMemoryQueue()
    return _queue

def get_telemetry() -> TelemetryTracker:
    return telemetry
