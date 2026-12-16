# pyright: reportImplicitOverride=false, reportAny=false, reportUnknownMemberType=false, reportUnknownVariableType=false, reportExplicitAny=false, reportDeprecated=false, reportUnannotatedClassAttribute=false, reportUnusedCallResult=false
import json
import secrets
import sqlite3
import asyncio
from typing import Any
from uuid import UUID
from datetime import datetime, timedelta, timezone

from arachne.domain.interfaces import ICollectionRepository
from arachne.domain.schemas import CollectionEnvelope, CollectionRecord, ClientMeta, ClientProfile
from arachne.adapters.store.db import get_db_session_ctx


# op당 교정(trial) 히스토리 보존 건수(무한 적재 방지).
_TRIALS_KEEP = 50


def _resolve_site_sync(conn: sqlite3.Connection, hostname: str, *, auto: bool = True) -> str | None:
    """hostname → site_id (specs/16 §5, D-siteid).

    매핑 존재 시 site_id 반환. 없고 auto=True면 불투명 site_id를 생성·매핑(자동).
    동일 conn 안에서 원자적으로 수행(upsert 경로와 트랜잭션 공유).
    """
    row = conn.execute(
        "SELECT site_id FROM site_hosts WHERE hostname = ?", (hostname,)
    ).fetchone()
    if row is not None:
        return row["site_id"] if isinstance(row, sqlite3.Row) else row[0]
    if not auto:
        return None
    now = datetime.now(timezone.utc).isoformat()
    new_site_id = "s_" + secrets.token_hex(6)
    # 경쟁 안전: 별칭을 OR IGNORE로 선점 → 실제 승자 site_id 재조회.
    # 동시 최초-목격 시 한쪽만 매핑되고, 패자는 자기 site_id를 버린다(고아 sites 미생성).
    conn.execute(
        "INSERT OR IGNORE INTO site_hosts (hostname, site_id, created_at) VALUES (?, ?, ?)",
        (hostname, new_site_id, now),
    )
    winner_row = conn.execute(
        "SELECT site_id FROM site_hosts WHERE hostname = ?", (hostname,)
    ).fetchone()
    winner = winner_row["site_id"] if isinstance(winner_row, sqlite3.Row) else winner_row[0]
    if winner == new_site_id:
        # 우리가 선점 → 사이트 레코드 생성(라벨 기본값=최초 hostname).
        conn.execute(
            "INSERT OR IGNORE INTO sites (site_id, name, created_at) VALUES (?, ?, ?)",
            (new_site_id, hostname, now),
        )
    return winner


class SqliteCollectionRepository(ICollectionRepository):
    """
    SQLite implementation of the ICollectionRepository interface.
    Uses sqlite3 wrapped in an asyncio thread pool executor for non-blocking I/O.
    """
    def __init__(self, db_url: str):
        self.db_url = db_url

    async def upsert(self, envelope: CollectionEnvelope, status: str = "stored") -> None:
        loop = asyncio.get_running_loop()
        
        task_id_str = str(envelope.task_id)
        stage = envelope.stage
        target = envelope.target
        payload_str = json.dumps(envelope.payload)
        
        client_meta_dict = envelope.client_meta.model_dump() if hasattr(envelope.client_meta, "model_dump") else envelope.client_meta.dict()
        client_meta_str = json.dumps(client_meta_dict)
        
        collected_at_str = envelope.collected_at.isoformat()  # 클라 수집 시각
        now_str = datetime.now(timezone.utc).isoformat()       # 서버 시각

        op_id = getattr(envelope, "op_id", None)
        client_id = getattr(envelope, "client_id", None)

        # processed_at = 저장(stored) 완료 시각. 아직 received(write-ahead)면 비워 둔다.
        processed_str = now_str if status == "stored" else None

        def _sync_upsert(conn: sqlite3.Connection) -> None:
            # site_id 자동 해석(hostname=target → 불투명 인덱스). 호스트 변경에도 불변.
            site_id = _resolve_site_sync(conn, target)
            # received_at = 서버 수신 시각(권위·동기화 커서). 최초 insert 시 1회 고정,
            # 이후 received→stored 전이에서 보존(덮어쓰지 않음). processed_at만 갱신.
            query = """
                INSERT INTO collections (task_id, stage, target, payload, client_meta, status, collected_at, received_at, processed_at, op_id, client_id, site_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(task_id, stage) DO UPDATE SET
                    target = excluded.target,
                    payload = excluded.payload,
                    client_meta = excluded.client_meta,
                    status = excluded.status,
                    processed_at = excluded.processed_at,
                    op_id = excluded.op_id,
                    client_id = excluded.client_id
                WHERE collections.op_id IS excluded.op_id  -- 다른 op 의 제출로 덮어쓰기·가로채기 금지
            """
            conn.execute(query, (task_id_str, stage, target, payload_str, client_meta_str, status, collected_at_str, now_str, processed_str, op_id, client_id, site_id))
            conn.commit()

        async with get_db_session_ctx(self.db_url) as conn:
            await loop.run_in_executor(None, _sync_upsert, conn)

    async def get(
        self, task_id: UUID | str, stage: str | None = None
    ) -> list[CollectionRecord]:
        loop = asyncio.get_running_loop()
        task_id_str = str(task_id)

        def _sync_get(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            if stage:
                query = "SELECT * FROM collections WHERE task_id = ? AND stage = ?"
                cursor = conn.execute(query, (task_id_str, stage))
            else:
                query = "SELECT * FROM collections WHERE task_id = ?"
                cursor = conn.execute(query, (task_id_str,))
            return cursor.fetchall()

        async with get_db_session_ctx(self.db_url) as conn:
            rows = await loop.run_in_executor(None, _sync_get, conn)

        def _parse_dt(value: str | None) -> datetime | None:
            if not value:
                return None
            if value.endswith("Z"):
                value = value[:-1] + "+00:00"
            return datetime.fromisoformat(value)

        records = []
        for row in rows:
            received_at = _parse_dt(row["received_at"])
            assert received_at is not None  # received_at 컬럼 NOT NULL
            processed_at = _parse_dt(row["processed_at"])
            # collected_at: 자기 컬럼 우선, 구 데이터(NULL)는 received_at 폴백.
            keys = row.keys()
            collected_raw = row["collected_at"] if "collected_at" in keys else None
            collected_at = _parse_dt(collected_raw) or received_at

            client_meta_data = json.loads(row["client_meta"])
            client_meta = ClientMeta(**client_meta_data)

            record = CollectionRecord(
                task_id=row["task_id"],
                stage=row["stage"],
                target=row["target"],
                collected_at=collected_at,
                payload=json.loads(row["payload"]),
                client_meta=client_meta,
                status=row["status"],
                received_at=received_at,
                processed_at=processed_at,
            )
            records.append(record)

        return records

    async def stats(self) -> dict[str, Any]:
        loop = asyncio.get_running_loop()

        def _sync_stats(conn: sqlite3.Connection) -> list[sqlite3.Row]:
            query = "SELECT target, stage, COUNT(*) as count FROM collections GROUP BY target, stage"
            cursor = conn.execute(query)
            return cursor.fetchall()

        async with get_db_session_ctx(self.db_url) as conn:
            rows = await loop.run_in_executor(None, _sync_stats, conn)

        stats_data: dict[str, Any] = {}
        for row in rows:
            target = row["target"]
            stage = row["stage"]
            count = row["count"]
            if target not in stats_data:
                stats_data[target] = {}
            stats_data[target][stage] = count

        return stats_data

    # -------------------------------------------------------------------------
    # Phase 1: Identity / Operator / Client 메서드
    # -------------------------------------------------------------------------

    def _new_op_id(self) -> str:
        """op_<24hex> 형식의 새 operator 토큰을 생성한다."""
        return "op_" + secrets.token_hex(12)

    async def issue_operator(self, label: str | None = None) -> str:
        """새 operator를 발급·저장하고 op_id를 반환한다."""
        loop = asyncio.get_running_loop()
        op_id = self._new_op_id()
        now_str = datetime.now(timezone.utc).isoformat()

        def _sync_insert(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO operators (op_id, label, created_at, last_seen) VALUES (?, ?, ?, ?)",
                (op_id, label, now_str, now_str),
            )
            conn.commit()

        async with get_db_session_ctx(self.db_url) as conn:
            await loop.run_in_executor(None, _sync_insert, conn)

        return op_id

    async def upsert_operator(self, op_id: str) -> None:
        """op_id가 operators에 없으면 lazy 생성. 있으면 last_seen 갱신."""
        loop = asyncio.get_running_loop()
        now_str = datetime.now(timezone.utc).isoformat()

        def _sync_upsert_op(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO operators (op_id, label, created_at, last_seen)
                VALUES (?, NULL, ?, ?)
                ON CONFLICT(op_id) DO UPDATE SET last_seen = excluded.last_seen
                """,
                (op_id, now_str, now_str),
            )
            conn.commit()

        async with get_db_session_ctx(self.db_url) as conn:
            await loop.run_in_executor(None, _sync_upsert_op, conn)

    async def upsert_client(
        self,
        op_id: str,
        client_id: str,
        meta: dict[str, Any] | None = None,
    ) -> ClientProfile:
        """client_id를 upsert(재방문 seen_count++)하고 ClientProfile을 반환한다."""
        loop = asyncio.get_running_loop()
        now_str = datetime.now(timezone.utc).isoformat()
        ua = (meta or {}).get("ua", "")

        def _sync_upsert_client(conn: sqlite3.Connection) -> sqlite3.Row:
            # 기존 레코드 조회
            row = conn.execute(
                "SELECT * FROM clients WHERE client_id = ?", (client_id,)
            ).fetchone()

            if row is None:
                # 신규
                conn.execute(
                    """
                    INSERT INTO clients (client_id, op_id, ua, first_seen, last_seen, seen_count)
                    VALUES (?, ?, ?, ?, ?, 1)
                    """,
                    (client_id, op_id, ua, now_str, now_str),
                )
                conn.commit()
                return conn.execute(
                    "SELECT * FROM clients WHERE client_id = ?", (client_id,)
                ).fetchone()
            else:
                # 재방문: seen_count++
                conn.execute(
                    """
                    UPDATE clients
                    SET last_seen = ?, seen_count = seen_count + 1, ua = ?
                    WHERE client_id = ?
                    """,
                    (now_str, ua, client_id),
                )
                conn.commit()
                return conn.execute(
                    "SELECT * FROM clients WHERE client_id = ?", (client_id,)
                ).fetchone()

        async with get_db_session_ctx(self.db_url) as conn:
            row = await loop.run_in_executor(None, _sync_upsert_client, conn)

        is_new = row["seen_count"] == 1
        return ClientProfile(
            op_id=row["op_id"],
            client_id=row["client_id"],
            is_new=is_new,
            seen_count=row["seen_count"],
            first_seen=datetime.fromisoformat(row["first_seen"]),
            last_seen=datetime.fromisoformat(row["last_seen"]),
            personalization={},
        )

    async def get_client(self, client_id: str) -> ClientProfile | None:
        """client_id로 ClientProfile을 조회한다. 없으면 None."""
        loop = asyncio.get_running_loop()

        def _sync_get_client(conn: sqlite3.Connection) -> sqlite3.Row | None:
            return conn.execute(
                "SELECT * FROM clients WHERE client_id = ?", (client_id,)
            ).fetchone()

        async with get_db_session_ctx(self.db_url) as conn:
            row = await loop.run_in_executor(None, _sync_get_client, conn)

        if row is None:
            return None

        return ClientProfile(
            op_id=row["op_id"],
            client_id=row["client_id"],
            is_new=False,
            seen_count=row["seen_count"],
            first_seen=datetime.fromisoformat(row["first_seen"]),
            last_seen=datetime.fromisoformat(row["last_seen"]),
            personalization={},
        )

    async def profile_by_op(self, op_id: str) -> dict[str, Any] | None:
        """op_id 기준 주체 집계 프로필을 반환한다. 미등록 op는 None."""
        loop = asyncio.get_running_loop()

        def _sync_profile(conn: sqlite3.Connection) -> dict[str, Any] | None:
            # operator 존재 확인
            op_row = conn.execute(
                "SELECT * FROM operators WHERE op_id = ?", (op_id,)
            ).fetchone()
            if op_row is None:
                return None

            # collections에서 op_id 기준 집계
            agg = conn.execute(
                """
                SELECT target, COUNT(*) as cnt,
                       MIN(received_at) as first_seen,
                       MAX(received_at) as last_seen
                FROM collections
                WHERE op_id = ?
                GROUP BY target
                """,
                (op_id,),
            ).fetchall()

            domains = [r["target"] for r in agg]
            collection_count = sum(r["cnt"] for r in agg)
            first_seen_vals = [r["first_seen"] for r in agg if r["first_seen"]]
            last_seen_vals = [r["last_seen"] for r in agg if r["last_seen"]]
            first_seen = min(first_seen_vals) if first_seen_vals else op_row["created_at"]
            last_seen = max(last_seen_vals) if last_seen_vals else op_row["last_seen"]

            return {
                "op_id": op_id,
                "domains": domains,
                "collection_count": collection_count,
                "first_seen": first_seen,
                "last_seen": last_seen,
            }

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _sync_profile, conn)

    # -----------------------------------------------------------------
    # v2-C: site_id 인덱스 관리 (specs/16 §5, D-siteid)
    # -----------------------------------------------------------------

    async def resolve_site(self, hostname: str, *, auto: bool = True) -> str | None:
        """hostname → site_id. auto면 미존재 시 생성·매핑."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> str | None:
            site_id = _resolve_site_sync(conn, hostname, auto=auto)
            conn.commit()
            return site_id

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    # -----------------------------------------------------------------
    # WebUI: 사이트(수집 타깃) 등록 + 수집 데이터 조회
    # -----------------------------------------------------------------

    async def add_target(self, host: str, selector: str, fields: list[str]) -> dict[str, Any]:
        """수집 타깃 등록/갱신(host PK). collect.selector/fields 를 커맨드 발행에 사용."""
        loop = asyncio.get_running_loop()
        now = datetime.now(timezone.utc).isoformat()
        fields_str = json.dumps(fields)

        def _run(conn: sqlite3.Connection) -> dict[str, Any]:
            conn.execute(
                "INSERT INTO targets (host, version, collect_selector, collect_fields, created_at) "
                "VALUES (?, 1, ?, ?, ?) "
                "ON CONFLICT(host) DO UPDATE SET "
                "collect_selector = excluded.collect_selector, "
                "collect_fields = excluded.collect_fields",
                (host, selector, fields_str, now),
            )
            conn.commit()
            return {"host": host, "selector": selector, "fields": fields}

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def list_targets(self) -> list[dict[str, Any]]:
        """등록된 수집 타깃 목록."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = conn.execute(
                "SELECT host, version, collect_selector, collect_fields, created_at "
                "FROM targets ORDER BY created_at DESC"
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                out.append({
                    "host": r["host"],
                    "version": r["version"],
                    "selector": r["collect_selector"],
                    "fields": json.loads(r["collect_fields"]) if r["collect_fields"] else [],
                    "created_at": r["created_at"],
                })
            return out

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def get_target(self, host: str) -> dict[str, Any] | None:
        """단일 타깃 설정 반환(커맨드 발행용). 미등록은 None."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> dict[str, Any] | None:
            r = conn.execute(
                "SELECT host, version, collect_selector, collect_fields FROM targets WHERE host = ?",
                (host,),
            ).fetchone()
            if r is None:
                return None
            return {
                "host": r["host"],
                "version": r["version"],
                "collect": {
                    "selector": r["collect_selector"],
                    "fields": json.loads(r["collect_fields"]) if r["collect_fields"] else [],
                },
            }

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def list_collections(
        self, op_id: str | None = None, limit: int = 50, *, target: str | None = None
    ) -> list[dict[str, Any]]:
        """최근 수집 데이터 목록(WebUI 데이터 확인·내보내기). op_id·target 지정 시 그것만."""
        loop = asyncio.get_running_loop()
        sql = ("SELECT task_id, stage, target, site_id, op_id, status, payload, collected_at, received_at "
               "FROM collections WHERE 1 = 1")
        params: list[Any] = []
        if op_id:
            sql += " AND op_id = ?"
            params.append(op_id)
        if target:
            sql += " AND target = ?"
            params.append(target)
        sql += " ORDER BY received_at DESC LIMIT ?"
        params.append(limit)

        def _run(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = conn.execute(sql, params).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                out.append({
                    "task_id": r["task_id"],
                    "stage": r["stage"],
                    "target": r["target"],
                    "site_id": r["site_id"],
                    "op_id": r["op_id"],
                    "status": r["status"],
                    "payload": json.loads(r["payload"]),
                    "collected_at": r["collected_at"],
                    "received_at": r["received_at"],
                })
            return out

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def list_operators(self) -> list[dict[str, Any]]:
        """발급된 운영자(북마크릿 주체) 목록 + 수집 건수(WebUI 북마크릿 탭)."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = conn.execute(
                "SELECT o.op_id, o.label, o.created_at, o.last_seen, "
                "(SELECT COUNT(*) FROM collections c WHERE c.op_id = o.op_id) AS cnt "
                "FROM operators o ORDER BY o.created_at DESC"
            ).fetchall()
            return [{
                "op_id": r["op_id"],
                "label": r["label"],
                "created_at": r["created_at"],
                "last_seen": r["last_seen"],
                "collection_count": r["cnt"],
            } for r in rows]

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    # -----------------------------------------------------------------
    # 라이브 교정 (specs/17): op 1:1 규칙 + 교정 히스토리
    # -----------------------------------------------------------------

    async def set_op_rule(
        self, op_id: str, host: str, selector: str, fields: list[str]
    ) -> dict[str, Any]:
        """북마크릿(op)에 수집 규칙을 1:1 저장(교정 완료 시 확정)."""
        loop = asyncio.get_running_loop()
        fields_str = json.dumps(fields)

        def _run(conn: sqlite3.Connection) -> dict[str, Any]:
            conn.execute(
                "UPDATE operators SET rule_host = ?, rule_selector = ?, rule_fields = ? "
                "WHERE op_id = ?",
                (host, selector, fields_str, op_id),
            )
            conn.commit()
            return {"op_id": op_id, "host": host, "selector": selector, "fields": fields}

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def get_op_rule(self, op_id: str) -> dict[str, Any] | None:
        """op의 저장된 수집 규칙(없으면 None). commands 발행이 op 우선 참조."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> dict[str, Any] | None:
            r = conn.execute(
                "SELECT rule_host, rule_selector, rule_fields FROM operators WHERE op_id = ?",
                (op_id,),
            ).fetchone()
            if r is None or not r["rule_selector"]:
                return None
            return {
                "host": r["rule_host"],
                "collect": {
                    "selector": r["rule_selector"],
                    "fields": json.loads(r["rule_fields"]) if r["rule_fields"] else [],
                },
            }

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def save_recipe(
        self, recipe_id: str, site_id: str | None, host: str | None, name: str,
        steps: list[dict[str, Any]], extract: dict[str, Any] | None, op_id: str | None,
    ) -> dict[str, Any]:
        """이름붙은 레시피 저장/갱신(site_id 귀속, host=적용 대상 라벨, 사이트당 N개)."""
        loop = asyncio.get_running_loop()
        now = datetime.now(timezone.utc).isoformat()
        steps_str = json.dumps(steps)
        extract_str = json.dumps(extract) if extract is not None else None

        def _run(conn: sqlite3.Connection) -> dict[str, Any]:
            conn.execute(
                "INSERT INTO recipes (recipe_id, site_id, host, name, steps_json, extract_json, created_by_op, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(recipe_id) DO UPDATE SET "
                "site_id=excluded.site_id, host=excluded.host, name=excluded.name, "
                "steps_json=excluded.steps_json, extract_json=excluded.extract_json, updated_at=excluded.updated_at",
                (recipe_id, site_id, host, name, steps_str, extract_str, op_id, now),
            )
            conn.commit()
            return {"recipe_id": recipe_id, "site_id": site_id, "host": host, "name": name}

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def delete_recipe(self, recipe_id: str) -> bool:
        """레시피 삭제."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> bool:
            cur = conn.execute("DELETE FROM recipes WHERE recipe_id = ?", (recipe_id,))
            conn.commit()
            return cur.rowcount > 0

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    def _row_to_recipe(self, r: sqlite3.Row) -> dict[str, Any]:
        keys = r.keys()
        return {
            "recipe_id": r["recipe_id"],
            "site_id": r["site_id"],
            "host": r["host"] if "host" in keys else None,
            "name": r["name"],
            "steps": json.loads(r["steps_json"]),
            "extract": json.loads(r["extract_json"]) if r["extract_json"] else None,
            "updated_at": r["updated_at"],
        }

    async def list_recipes(self, site_id: str | None = None) -> list[dict[str, Any]]:
        """레시피 목록(site_id 지정 시 그 사이트만)."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            if site_id:
                rows = conn.execute(
                    "SELECT * FROM recipes WHERE site_id = ? ORDER BY updated_at DESC",
                    (site_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM recipes ORDER BY updated_at DESC").fetchall()
            return [self._row_to_recipe(r) for r in rows]

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def get_recipe(self, recipe_id: str) -> dict[str, Any] | None:
        """단건 레시피."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> dict[str, Any] | None:
            r = conn.execute("SELECT * FROM recipes WHERE recipe_id = ?", (recipe_id,)).fetchone()
            return self._row_to_recipe(r) if r is not None else None

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def add_trial(
        self, op_id: str, host: str | None, selector: str | None, payload: dict[str, Any]
    ) -> None:
        """교정(trial) 결과를 히스토리에 적재(실수집과 분리)."""
        loop = asyncio.get_running_loop()
        now = datetime.now(timezone.utc).isoformat()
        payload_str = json.dumps(payload)

        def _run(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO trials (op_id, host, selector, payload, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (op_id, host, selector, payload_str, now),
            )
            # 보존: op당 최근 TRIALS_KEEP건만 유지(무한 적재 방지).
            conn.execute(
                "DELETE FROM trials WHERE op_id = ? AND id NOT IN "
                "(SELECT id FROM trials WHERE op_id = ? ORDER BY id DESC LIMIT ?)",
                (op_id, op_id, _TRIALS_KEEP),
            )
            conn.commit()

        async with get_db_session_ctx(self.db_url) as conn:
            await loop.run_in_executor(None, _run, conn)

    async def list_trials(self, op_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """op의 교정 히스토리(최근순)."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = conn.execute(
                "SELECT host, selector, payload, created_at FROM trials "
                "WHERE op_id = ? ORDER BY id DESC LIMIT ?",
                (op_id, limit),
            ).fetchall()
            return [{
                "host": r["host"],
                "selector": r["selector"],
                "payload": json.loads(r["payload"]),
                "created_at": r["created_at"],
            } for r in rows]

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def last_client_url(self, op_id: str) -> str | None:
        """op의 최근 수집 봉투 client_meta.url(없으면 None).

        frame_extract 서버측 origin 검증용(specs/22 §6, 방어 심층화). 알 수 없으면 None을
        반환해 서버는 통과시키고 클라이언트 검증에 맡긴다(known origin이 다를 때만 서버가 차단).
        """
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> str | None:
            r = conn.execute(
                "SELECT client_meta FROM collections WHERE op_id = ? ORDER BY id DESC LIMIT 1",
                (op_id,),
            ).fetchone()
            if r is None or not r["client_meta"]:
                return None
            try:
                url = json.loads(r["client_meta"]).get("url")
                return str(url) if url else None
            except Exception:
                return None

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def rename_operator(self, op_id: str, label: str) -> bool:
        """북마크릿(operator) 라벨 수정."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> bool:
            cur = conn.execute("UPDATE operators SET label = ? WHERE op_id = ?", (label, op_id))
            conn.commit()
            return cur.rowcount > 0

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def delete_operator(self, op_id: str) -> bool:
        """북마크릿(operator) 삭제 + 그 op의 client. 수집 데이터·레시피는 보존."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> bool:
            conn.execute("DELETE FROM clients WHERE op_id = ?", (op_id,))
            cur = conn.execute("DELETE FROM operators WHERE op_id = ?", (op_id,))
            conn.commit()
            return cur.rowcount > 0

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def reprocess_received(self) -> int:
        """워커 실패·큐 드롭으로 'received'에 멈춘 수집을 'stored'로 복구. 복구 수 반환."""
        loop = asyncio.get_running_loop()
        now = datetime.now(timezone.utc).isoformat()

        def _run(conn: sqlite3.Connection) -> int:
            cur = conn.execute(
                "UPDATE collections SET status='stored', processed_at=? WHERE status='received'",
                (now,),
            )
            conn.commit()
            return cur.rowcount

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def purge_older_than(self, days: int) -> int:
        """`received_at`이 `days`일보다 오래된 수집 데이터를 일괄 삭제(specs/08 §3, PII/보존정책).
        `days<=0`이면 아무것도 지우지 않고 0 반환(안전 기본 — 호출자가 opt-in 값을 넘겨야 삭제)."""
        if days <= 0:
            return 0
        loop = asyncio.get_running_loop()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()

        def _run(conn: sqlite3.Connection) -> int:
            cur = conn.execute("DELETE FROM collections WHERE received_at < ?", (cutoff,))
            conn.commit()
            return cur.rowcount

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def delete_collection(self, task_id: str, stage: str) -> bool:
        """수집 데이터 1건(task_id+stage) 삭제."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(
                "DELETE FROM collections WHERE task_id = ? AND stage = ?", (task_id, stage)
            )
            conn.commit()
            return cur.rowcount > 0

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def delete_target(self, host: str) -> bool:
        """수집 사이트 등록 해제. 이미 수집된 데이터는 보존(규칙만 제거)."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> bool:
            cur = conn.execute("DELETE FROM targets WHERE host = ?", (host,))
            conn.commit()
            return cur.rowcount > 0

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def rename_site(self, site_id: str, name: str) -> None:
        """사이트 라벨(name) 변경. collections.site_id 는 불변(과거 데이터 보존)."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> None:
            conn.execute("UPDATE sites SET name = ? WHERE site_id = ?", (name, site_id))
            conn.commit()

        async with get_db_session_ctx(self.db_url) as conn:
            await loop.run_in_executor(None, _run, conn)

    async def add_host_alias(self, hostname: str, site_id: str) -> None:
        """기존 site_id 에 추가 hostname 별칭(N:1)을 매핑(수동)."""
        loop = asyncio.get_running_loop()
        now = datetime.now(timezone.utc).isoformat()

        def _run(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT OR REPLACE INTO site_hosts (hostname, site_id, created_at) "
                "VALUES (?, ?, ?)",
                (hostname, site_id, now),
            )
            conn.commit()

        async with get_db_session_ctx(self.db_url) as conn:
            await loop.run_in_executor(None, _run, conn)

    async def get_site(self, site_id: str) -> dict[str, Any] | None:
        """site_id 의 사이트 레코드(라벨 포함) 반환."""
        loop = asyncio.get_running_loop()

        def _run(conn: sqlite3.Connection) -> dict[str, Any] | None:
            row = conn.execute(
                "SELECT site_id, name, created_at FROM sites WHERE site_id = ?",
                (site_id,),
            ).fetchone()
            return dict(row) if row is not None else None

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)

    async def sync_delta(
        self, op_id: str, since: str | None = None, *, site_id: str | None = None
    ) -> list[dict[str, Any]]:
        """op_id 의 since(ISO) 이후 수집 델타를 site_id 별로 반환(specs/16 §7).

        서버=정본. cursor(since) 이후 레코드(received·stored 모두) → 클라가 localStorage 누적.
        status 로 거르지 않는다: 커서가 received_at 이라, 아직 received 인 행을 건너뛰면 그 뒤 행으로 커서가
        넘어간 다음 stored 가 되어도 다시는 내려가지 않는다(영구 누락). received 도 내용은 완전한 수집분이다.
        site_id 를 주면 그 사이트 것만(sync.js 는 요청 페이지의 사이트로 항상 좁힌다).
        """
        loop = asyncio.get_running_loop()
        sql = "SELECT site_id, target, stage, payload, received_at FROM collections WHERE op_id = ?"
        params: list[Any] = [op_id]
        if since:
            sql += " AND received_at > ?"
            params.append(since)
        if site_id:
            sql += " AND site_id = ?"
            params.append(site_id)
        sql += " ORDER BY received_at ASC"

        def _run(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            rows = conn.execute(sql, params).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                out.append({
                    "site_id": r["site_id"],
                    "target": r["target"],
                    "stage": r["stage"],
                    "payload": json.loads(r["payload"]),
                    "received_at": r["received_at"],
                })
            return out

        async with get_db_session_ctx(self.db_url) as conn:
            return await loop.run_in_executor(None, _run, conn)
