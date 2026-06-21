import sqlite3
import asyncio
from pathlib import Path
from contextlib import asynccontextmanager
from typing import AsyncGenerator

def get_db_path(db_url: str) -> str:
    """Extract SQLite db path from URL format."""
    path = db_url
    if ":///" in path:
        path = path.split(":///", 1)[1]
    elif "://" in path:
        path = path.split("://", 1)[1]
    return path

def _sync_init_db(db_path: str) -> None:
    if db_path != ":memory:":
        # Ensure directories exist
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=5000;")

        # Create tasks table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                task_id TEXT PRIMARY KEY,
                target TEXT NOT NULL,
                version INTEGER NOT NULL,
                script TEXT NOT NULL,
                actions TEXT NOT NULL,
                ttl_seconds INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
        """)
        
        # Create collections table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS collections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                stage TEXT NOT NULL,
                target TEXT NOT NULL,
                payload TEXT NOT NULL,
                client_meta TEXT NOT NULL,
                status TEXT NOT NULL,
                received_at TEXT NOT NULL,
                processed_at TEXT,
                op_id TEXT,
                client_id TEXT,
                UNIQUE(task_id, stage)
            );
        """)

        # Phase 1: 식별 테이블 — operators (주체 토큰)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS operators (
                op_id TEXT PRIMARY KEY,
                label TEXT,
                created_at TEXT NOT NULL,
                last_seen TEXT NOT NULL
            );
        """)

        # Phase 1: 식별 테이블 — clients (도메인별 익명 세션)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS clients (
                client_id TEXT PRIMARY KEY,
                op_id TEXT NOT NULL,
                ua TEXT,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                seen_count INTEGER NOT NULL DEFAULT 1
            );
        """)

        # v2-C: site_id 인덱스 매핑 (specs/16 §5, D-siteid)
        # sites = 불투명 안정 인덱스(surrogate). name 은 가변 라벨.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sites (
                site_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
        """)
        # site_hosts = hostname(가변 별칭) → site_id (N:1)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS site_hosts (
                hostname TEXT PRIMARY KEY,
                site_id TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
        """)

        # 교정(라이브 제어) 히스토리 — 실수집(collections)과 분리(specs/17, D4)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS trials (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                op_id TEXT NOT NULL,
                host TEXT,
                selector TEXT,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
        """)
        # 액션 레시피 — site_id 귀속, 사이트당 N개 (specs/17). host=적용 대상 표시 라벨.
        conn.execute("""
            CREATE TABLE IF NOT EXISTS recipes (
                recipe_id TEXT PRIMARY KEY,
                site_id TEXT,
                host TEXT,
                name TEXT NOT NULL,
                steps_json TEXT NOT NULL,
                extract_json TEXT,
                created_by_op TEXT,
                updated_at TEXT NOT NULL
            );
        """)
        try:
            conn.execute("ALTER TABLE recipes ADD COLUMN host TEXT;")
        except Exception:
            pass  # 이미 존재
        # 북마크릿(op)별 수집 규칙 컬럼 — op 1:1 (specs/17, D2)
        for _col in ("rule_host", "rule_selector", "rule_fields"):
            try:
                conn.execute(f"ALTER TABLE operators ADD COLUMN {_col} TEXT;")
            except Exception:
                pass

        # WebUI: 런타임 사이트(수집 타깃) 등록 테이블
        conn.execute("""
            CREATE TABLE IF NOT EXISTS targets (
                host TEXT PRIMARY KEY,
                version INTEGER NOT NULL DEFAULT 1,
                collect_selector TEXT,
                collect_fields TEXT,
                created_at TEXT NOT NULL
            );
        """)

        # 기존 collections 테이블에 op_id/client_id/site_id/collected_at 컬럼 추가 (마이그레이션)
        # collected_at = 클라 수집 시각, received_at = 서버 수신 시각(권위·동기화 커서).
        for _col in ("op_id", "client_id", "site_id", "collected_at"):
            try:
                conn.execute(f"ALTER TABLE collections ADD COLUMN {_col} TEXT;")
            except Exception:
                pass  # 이미 존재하면 무시

        # 조회 패턴 인덱스(풀스캔 방지) — collections.op_id(11x)·received_at, recipes.site_id, trials.op_id
        for _idx in (
            "CREATE INDEX IF NOT EXISTS idx_collections_op ON collections(op_id);",
            "CREATE INDEX IF NOT EXISTS idx_collections_received ON collections(received_at);",
            "CREATE INDEX IF NOT EXISTS idx_recipes_site ON recipes(site_id);",
            "CREATE INDEX IF NOT EXISTS idx_trials_op ON trials(op_id);",
        ):
            try:
                conn.execute(_idx)
            except Exception:
                pass

        conn.commit()
    finally:
        conn.close()

async def init_db(db_url: str) -> None:
    db_path = get_db_path(db_url)
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, _sync_init_db, db_path)

@asynccontextmanager
async def get_db_session_ctx(db_url: str) -> AsyncGenerator[sqlite3.Connection, None]:
    db_path = get_db_path(db_url)
    loop = asyncio.get_running_loop()
    
    def connect() -> sqlite3.Connection:
        conn = sqlite3.connect(db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA synchronous=NORMAL;")
        # 단일 라이터가 아닌 현실(collect 핸들러 직접쓰기 + 워커 쓰기)에서 동시 쓰기
        # 락 경합 시 즉시 실패(SQLITE_BUSY) 대신 최대 5s 대기·재시도. (journal_mode=WAL은
        # DB 파일 전역 영속 설정이므로 init_db 1회로 충분 — 매 연결 재설정 불필요.)
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    conn = await loop.run_in_executor(None, connect)
    try:
        yield conn
    finally:
        await loop.run_in_executor(None, conn.close)
