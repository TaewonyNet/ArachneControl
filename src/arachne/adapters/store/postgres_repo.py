# -*- coding: utf-8 -*-
"""PostgreSQL 구현체(D-pg-optional, `specs/30`).

`SqliteCollectionRepository`와 **동일한 공개 메서드 시그니처**를 제공한다(`api/deps.py`의
`CollectionRepo` 유니언 타입으로 두 구현을 상호교체). DB_URL 스킴이 `postgres(ql)://`일 때
`get_repo()`가 이 클래스를 선택한다.

asyncpg는 네이티브 async라 sqlite 쪽의 `run_in_executor` 스레드풀 우회가 불필요 —
커넥션 풀(`db.get_pg_pool`)에서 바로 `await`한다. 타임스탬프는 sqlite와 동일하게 ISO 문자열
TEXT 컬럼으로 저장(두 백엔드의 파싱 로직을 완전히 동일하게 유지하기 위함 — 네이티브
TIMESTAMPTZ로 바꾸면 두 구현의 datetime 왕복 동작이 미묘하게 갈릴 위험이 있다).
"""
import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from arachne.adapters.store.db import get_pg_pool
from arachne.domain.interfaces import ICollectionRepository
from arachne.domain.schemas import CollectionEnvelope, CollectionRecord, ClientMeta, ClientProfile

_TRIALS_KEEP = 50


def _affected(status: str) -> int:
    """asyncpg execute() status tag('DELETE 3'·'UPDATE 1'·'INSERT 0 1')에서 영향 행수 추출."""
    try:
        return int(status.rsplit(" ", 1)[-1])
    except (ValueError, IndexError):
        return 0


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return datetime.fromisoformat(value)


class PostgresCollectionRepository(ICollectionRepository):
    """SQLite 구현과 동일한 인터페이스의 PostgreSQL 백엔드."""

    def __init__(self, db_url: str):
        self.db_url = db_url

    async def _pool(self):  # type: ignore[no-untyped-def]
        return await get_pg_pool(self.db_url)

    async def _resolve_site(self, conn: Any, hostname: str, *, auto: bool = True) -> str | None:
        row = await conn.fetchrow("SELECT site_id FROM site_hosts WHERE hostname = $1", hostname)
        if row is not None:
            return row["site_id"]
        if not auto:
            return None
        now = datetime.now(timezone.utc).isoformat()
        new_site_id = "s_" + secrets.token_hex(6)
        await conn.execute(
            "INSERT INTO site_hosts (hostname, site_id, created_at) VALUES ($1, $2, $3) "
            "ON CONFLICT (hostname) DO NOTHING",
            hostname, new_site_id, now,
        )
        winner_row = await conn.fetchrow("SELECT site_id FROM site_hosts WHERE hostname = $1", hostname)
        winner = winner_row["site_id"]
        if winner == new_site_id:
            await conn.execute(
                "INSERT INTO sites (site_id, name, created_at) VALUES ($1, $2, $3) "
                "ON CONFLICT (site_id) DO NOTHING",
                new_site_id, hostname, now,
            )
        return winner

    # -------------------------------------------------------------------
    # ICollectionRepository
    # -------------------------------------------------------------------

    async def upsert(self, envelope: CollectionEnvelope, status: str = "stored") -> None:
        pool = await self._pool()
        task_id_str = str(envelope.task_id)
        payload_str = json.dumps(envelope.payload)
        client_meta_dict = (
            envelope.client_meta.model_dump() if hasattr(envelope.client_meta, "model_dump")
            else envelope.client_meta.dict()
        )
        client_meta_str = json.dumps(client_meta_dict)
        collected_at_str = envelope.collected_at.isoformat()
        now_str = datetime.now(timezone.utc).isoformat()
        # processed_at = 저장(stored) 완료 시각. 아직 received(write-ahead)면 비워 둔다.
        processed_str = now_str if status == "stored" else None
        op_id = getattr(envelope, "op_id", None)
        client_id = getattr(envelope, "client_id", None)

        async with pool.acquire() as conn:
            async with conn.transaction():
                site_id = await self._resolve_site(conn, envelope.target)
                await conn.execute(
                    """
                    INSERT INTO collections
                        (task_id, stage, target, payload, client_meta, status,
                         collected_at, received_at, processed_at, op_id, client_id, site_id)
                    VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)
                    ON CONFLICT (task_id, stage) DO UPDATE SET
                        target = excluded.target,
                        payload = excluded.payload,
                        client_meta = excluded.client_meta,
                        status = excluded.status,
                        processed_at = excluded.processed_at,
                        op_id = excluded.op_id,
                        client_id = excluded.client_id
                    WHERE collections.op_id IS NOT DISTINCT FROM excluded.op_id
                    """,
                    task_id_str, envelope.stage, envelope.target, payload_str, client_meta_str,
                    status, collected_at_str, now_str, processed_str, op_id, client_id, site_id,
                )

    async def get(self, task_id: UUID | str, stage: str | None = None) -> list[CollectionRecord]:
        pool = await self._pool()
        task_id_str = str(task_id)
        async with pool.acquire() as conn:
            if stage:
                rows = await conn.fetch(
                    "SELECT * FROM collections WHERE task_id = $1 AND stage = $2", task_id_str, stage
                )
            else:
                rows = await conn.fetch("SELECT * FROM collections WHERE task_id = $1", task_id_str)

        records: list[CollectionRecord] = []
        for row in rows:
            received_at = _parse_dt(row["received_at"])
            assert received_at is not None
            processed_at = _parse_dt(row["processed_at"])
            collected_raw = row["collected_at"] if "collected_at" in row.keys() else None
            collected_at = _parse_dt(collected_raw) or received_at
            client_meta = ClientMeta(**json.loads(row["client_meta"]))
            records.append(CollectionRecord(
                task_id=row["task_id"], stage=row["stage"], target=row["target"],
                collected_at=collected_at, payload=json.loads(row["payload"]),
                client_meta=client_meta, status=row["status"],
                received_at=received_at, processed_at=processed_at,
            ))
        return records

    async def stats(self) -> dict[str, Any]:
        pool = await self._pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT target, stage, COUNT(*) as count FROM collections GROUP BY target, stage"
            )
        stats_data: dict[str, Any] = {}
        for row in rows:
            stats_data.setdefault(row["target"], {})[row["stage"]] = row["count"]
        return stats_data

    # -------------------------------------------------------------------
    # Identity / Operator / Client
    # -------------------------------------------------------------------

    def _new_op_id(self) -> str:
        return "op_" + secrets.token_hex(12)

    async def issue_operator(self, label: str | None = None) -> str:
        pool = await self._pool()
        op_id = self._new_op_id()
        now_str = datetime.now(timezone.utc).isoformat()
        async with pool.acquire() as conn:
            await conn.execute(
                "INSERT INTO operators (op_id, label, created_at, last_seen) VALUES ($1,$2,$3,$4)",
                op_id, label, now_str, now_str,
            )
        return op_id

    async def upsert_operator(self, op_id: str) -> None:
        pool = await self._pool()
        now_str = datetime.now(timezone.utc).isoformat()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO operators (op_id, label, created_at, last_seen)
                VALUES ($1, NULL, $2, $3)
                ON CONFLICT (op_id) DO UPDATE SET last_seen = excluded.last_seen
                """,
                op_id, now_str, now_str,
            )

    async def upsert_client(
        self, op_id: str, client_id: str, meta: dict[str, Any] | None = None,
    ) -> ClientProfile:
        pool = await self._pool()
        now_str = datetime.now(timezone.utc).isoformat()
        ua = (meta or {}).get("ua", "")
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO clients (client_id, op_id, ua, first_seen, last_seen, seen_count)
                VALUES ($1, $2, $3, $4, $4, 1)
                ON CONFLICT (client_id) DO UPDATE SET
                    last_seen = excluded.last_seen,
                    seen_count = clients.seen_count + 1,
                    ua = excluded.ua
                RETURNING *
                """,
                client_id, op_id, ua, now_str,
            )
        is_new = row["seen_count"] == 1
        return ClientProfile(
            op_id=row["op_id"], client_id=row["client_id"], is_new=is_new,
            seen_count=row["seen_count"],
            first_seen=datetime.fromisoformat(row["first_seen"]),
            last_seen=datetime.fromisoformat(row["last_seen"]),
            personalization={},
        )

    async def get_client(self, client_id: str) -> ClientProfile | None:
        pool = await self._pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT * FROM clients WHERE client_id = $1", client_id)
        if row is None:
            return None
        return ClientProfile(
            op_id=row["op_id"], client_id=row["client_id"], is_new=False,
            seen_count=row["seen_count"],
            first_seen=datetime.fromisoformat(row["first_seen"]),
            last_seen=datetime.fromisoformat(row["last_seen"]),
            personalization={},
        )

    async def profile_by_op(self, op_id: str) -> dict[str, Any] | None:
        pool = await self._pool()
        async with pool.acquire() as conn:
            op_row = await conn.fetchrow("SELECT * FROM operators WHERE op_id = $1", op_id)
            if op_row is None:
                return None
            agg = await conn.fetch(
                """
                SELECT target, COUNT(*) as cnt, MIN(received_at) as first_seen, MAX(received_at) as last_seen
                FROM collections WHERE op_id = $1 GROUP BY target
                """,
                op_id,
            )
        domains = [r["target"] for r in agg]
        collection_count = sum(r["cnt"] for r in agg)
        first_seen_vals = [r["first_seen"] for r in agg if r["first_seen"]]
        last_seen_vals = [r["last_seen"] for r in agg if r["last_seen"]]
        first_seen = min(first_seen_vals) if first_seen_vals else op_row["created_at"]
        last_seen = max(last_seen_vals) if last_seen_vals else op_row["last_seen"]
        return {
            "op_id": op_id, "domains": domains, "collection_count": collection_count,
            "first_seen": first_seen, "last_seen": last_seen,
        }

    # -------------------------------------------------------------------
    # site_id 인덱스 관리
    # -------------------------------------------------------------------

    async def resolve_site(self, hostname: str, *, auto: bool = True) -> str | None:
        pool = await self._pool()
        async with pool.acquire() as conn:
            async with conn.transaction():
                return await self._resolve_site(conn, hostname, auto=auto)

    # -------------------------------------------------------------------
    # WebUI: 사이트(수집 타깃) 등록 + 수집 데이터 조회
    # -------------------------------------------------------------------

    async def add_target(self, host: str, selector: str, fields: list[str]) -> dict[str, Any]:
        pool = await self._pool()
        now = datetime.now(timezone.utc).isoformat()
        fields_str = json.dumps(fields)
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO targets (host, version, collect_selector, collect_fields, created_at)
                VALUES ($1, 1, $2, $3, $4)
                ON CONFLICT (host) DO UPDATE SET
                    collect_selector = excluded.collect_selector,
                    collect_fields = excluded.collect_fields
                """,
                host, selector, fields_str, now,
            )
        return {"host": host, "selector": selector, "fields": fields}

    async def list_targets(self) -> list[dict[str, Any]]:
        pool = await self._pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT host, version, collect_selector, collect_fields, created_at "
                "FROM targets ORDER BY created_at DESC"
            )
        return [{
            "host": r["host"], "version": r["version"], "selector": r["collect_selector"],
            "fields": json.loads(r["collect_fields"]) if r["collect_fields"] else [],
            "created_at": r["created_at"],
        } for r in rows]

    async def get_target(self, host: str) -> dict[str, Any] | None:
        pool = await self._pool()
        async with pool.acquire() as conn:
            r = await conn.fetchrow(
                "SELECT host, version, collect_selector, collect_fields FROM targets WHERE host = $1",
                host,
            )
        if r is None:
            return None
        return {
            "host": r["host"], "version": r["version"],
            "collect": {
                "selector": r["collect_selector"],
                "fields": json.loads(r["collect_fields"]) if r["collect_fields"] else [],
            },
        }

    async def list_collections(
        self, op_id: str | None = None, limit: int = 50, *, target: str | None = None
    ) -> list[dict[str, Any]]:
        sql = ("SELECT task_id, stage, target, site_id, op_id, status, payload, collected_at, received_at "
               "FROM collections WHERE TRUE")
        params: list[Any] = []
        if op_id:
            params.append(op_id)
            sql += f" AND op_id = ${len(params)}"
        if target:
            params.append(target)
            sql += f" AND target = ${len(params)}"
        params.append(limit)
        sql += f" ORDER BY received_at DESC LIMIT ${len(params)}"
        pool = await self._pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
        return [{
            "task_id": r["task_id"], "stage": r["stage"], "target": r["target"],
            "site_id": r["site_id"], "op_id": r["op_id"], "status": r["status"],
            "payload": json.loads(r["payload"]), "collected_at": r["collected_at"],
            "received_at": r["received_at"],
        } for r in rows]

    async def list_operators(self) -> list[dict[str, Any]]:
        pool = await self._pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT o.op_id, o.label, o.created_at, o.last_seen, "
                "(SELECT COUNT(*) FROM collections c WHERE c.op_id = o.op_id) AS cnt "
                "FROM operators o ORDER BY o.created_at DESC"
            )
        return [{
            "op_id": r["op_id"], "label": r["label"], "created_at": r["created_at"],
            "last_seen": r["last_seen"], "collection_count": r["cnt"],
        } for r in rows]

    # -------------------------------------------------------------------
    # 라이브 교정: op 1:1 규칙 + 교정 히스토리
    # -------------------------------------------------------------------

    async def set_op_rule(self, op_id: str, host: str, selector: str, fields: list[str]) -> dict[str, Any]:
        pool = await self._pool()
        fields_str = json.dumps(fields)
        async with pool.acquire() as conn:
            await conn.execute(
                "UPDATE operators SET rule_host = $1, rule_selector = $2, rule_fields = $3 WHERE op_id = $4",
                host, selector, fields_str, op_id,
            )
        return {"op_id": op_id, "host": host, "selector": selector, "fields": fields}

    async def get_op_rule(self, op_id: str) -> dict[str, Any] | None:
        pool = await self._pool()
        async with pool.acquire() as conn:
            r = await conn.fetchrow(
                "SELECT rule_host, rule_selector, rule_fields FROM operators WHERE op_id = $1", op_id
            )
        if r is None or not r["rule_selector"]:
            return None
        return {
            "host": r["rule_host"],
            "collect": {
                "selector": r["rule_selector"],
                "fields": json.loads(r["rule_fields"]) if r["rule_fields"] else [],
            },
        }

    async def save_recipe(
        self, recipe_id: str, site_id: str | None, host: str | None, name: str,
        steps: list[dict[str, Any]], extract: dict[str, Any] | None, op_id: str | None,
    ) -> dict[str, Any]:
        pool = await self._pool()
        now = datetime.now(timezone.utc).isoformat()
        steps_str = json.dumps(steps)
        extract_str = json.dumps(extract) if extract is not None else None
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO recipes (recipe_id, site_id, host, name, steps_json, extract_json, created_by_op, updated_at)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
                ON CONFLICT (recipe_id) DO UPDATE SET
                    site_id=excluded.site_id, host=excluded.host, name=excluded.name,
                    steps_json=excluded.steps_json, extract_json=excluded.extract_json, updated_at=excluded.updated_at
                """,
                recipe_id, site_id, host, name, steps_str, extract_str, op_id, now,
            )
        return {"recipe_id": recipe_id, "site_id": site_id, "host": host, "name": name}

    async def delete_recipe(self, recipe_id: str) -> bool:
        pool = await self._pool()
        async with pool.acquire() as conn:
            status = await conn.execute("DELETE FROM recipes WHERE recipe_id = $1", recipe_id)
        return _affected(status) > 0

    def _row_to_recipe(self, r: Any) -> dict[str, Any]:
        keys = r.keys()
        return {
            "recipe_id": r["recipe_id"], "site_id": r["site_id"],
            "host": r["host"] if "host" in keys else None,
            "name": r["name"], "steps": json.loads(r["steps_json"]),
            "extract": json.loads(r["extract_json"]) if r["extract_json"] else None,
            "updated_at": r["updated_at"],
        }

    async def list_recipes(self, site_id: str | None = None) -> list[dict[str, Any]]:
        pool = await self._pool()
        async with pool.acquire() as conn:
            if site_id:
                rows = await conn.fetch(
                    "SELECT * FROM recipes WHERE site_id = $1 ORDER BY updated_at DESC", site_id
                )
            else:
                rows = await conn.fetch("SELECT * FROM recipes ORDER BY updated_at DESC")
        return [self._row_to_recipe(r) for r in rows]

    async def get_recipe(self, recipe_id: str) -> dict[str, Any] | None:
        pool = await self._pool()
        async with pool.acquire() as conn:
            r = await conn.fetchrow("SELECT * FROM recipes WHERE recipe_id = $1", recipe_id)
        return self._row_to_recipe(r) if r is not None else None

    async def add_trial(
        self, op_id: str, host: str | None, selector: str | None, payload: dict[str, Any]
    ) -> None:
        pool = await self._pool()
        now = datetime.now(timezone.utc).isoformat()
        payload_str = json.dumps(payload)
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    "INSERT INTO trials (op_id, host, selector, payload, created_at) VALUES ($1,$2,$3,$4,$5)",
                    op_id, host, selector, payload_str, now,
                )
                await conn.execute(
                    "DELETE FROM trials WHERE op_id = $1 AND id NOT IN "
                    "(SELECT id FROM trials WHERE op_id = $1 ORDER BY id DESC LIMIT $2)",
                    op_id, _TRIALS_KEEP,
                )

    async def list_trials(self, op_id: str, limit: int = 20) -> list[dict[str, Any]]:
        pool = await self._pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT host, selector, payload, created_at FROM trials "
                "WHERE op_id = $1 ORDER BY id DESC LIMIT $2",
                op_id, limit,
            )
        return [{
            "host": r["host"], "selector": r["selector"],
            "payload": json.loads(r["payload"]), "created_at": r["created_at"],
        } for r in rows]

    async def last_client_url(self, op_id: str) -> str | None:
        pool = await self._pool()
        async with pool.acquire() as conn:
            r = await conn.fetchrow(
                "SELECT client_meta FROM collections WHERE op_id = $1 ORDER BY id DESC LIMIT 1", op_id
            )
        if r is None or not r["client_meta"]:
            return None
        try:
            url = json.loads(r["client_meta"]).get("url")
            return str(url) if url else None
        except Exception:
            return None

    async def rename_operator(self, op_id: str, label: str) -> bool:
        pool = await self._pool()
        async with pool.acquire() as conn:
            status = await conn.execute("UPDATE operators SET label = $1 WHERE op_id = $2", label, op_id)
        return _affected(status) > 0

    async def delete_operator(self, op_id: str) -> bool:
        pool = await self._pool()
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute("DELETE FROM clients WHERE op_id = $1", op_id)
                status = await conn.execute("DELETE FROM operators WHERE op_id = $1", op_id)
        return _affected(status) > 0

    async def reprocess_received(self) -> int:
        pool = await self._pool()
        now = datetime.now(timezone.utc).isoformat()
        async with pool.acquire() as conn:
            status = await conn.execute(
                "UPDATE collections SET status='stored', processed_at=$1 WHERE status='received'", now
            )
        return _affected(status)

    async def purge_older_than(self, days: int) -> int:
        if days <= 0:
            return 0
        pool = await self._pool()
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        async with pool.acquire() as conn:
            status = await conn.execute("DELETE FROM collections WHERE received_at < $1", cutoff)
        return _affected(status)

    async def delete_collection(self, task_id: str, stage: str) -> bool:
        pool = await self._pool()
        async with pool.acquire() as conn:
            status = await conn.execute(
                "DELETE FROM collections WHERE task_id = $1 AND stage = $2", task_id, stage
            )
        return _affected(status) > 0

    async def delete_target(self, host: str) -> bool:
        pool = await self._pool()
        async with pool.acquire() as conn:
            status = await conn.execute("DELETE FROM targets WHERE host = $1", host)
        return _affected(status) > 0

    async def rename_site(self, site_id: str, name: str) -> None:
        pool = await self._pool()
        async with pool.acquire() as conn:
            await conn.execute("UPDATE sites SET name = $1 WHERE site_id = $2", name, site_id)

    async def add_host_alias(self, hostname: str, site_id: str) -> None:
        pool = await self._pool()
        now = datetime.now(timezone.utc).isoformat()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO site_hosts (hostname, site_id, created_at) VALUES ($1, $2, $3)
                ON CONFLICT (hostname) DO UPDATE SET site_id = excluded.site_id, created_at = excluded.created_at
                """,
                hostname, site_id, now,
            )

    async def get_site(self, site_id: str) -> dict[str, Any] | None:
        pool = await self._pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT site_id, name, created_at FROM sites WHERE site_id = $1", site_id
            )
        return dict(row) if row is not None else None

    async def sync_delta(
        self, op_id: str, since: str | None = None, *, site_id: str | None = None
    ) -> list[dict[str, Any]]:
        """SqliteCollectionRepository.sync_delta 와 같다 — status 로 거르지 않는 이유도 그쪽 참고."""
        sql = "SELECT site_id, target, stage, payload, received_at FROM collections WHERE op_id = $1"
        params: list[Any] = [op_id]
        if since:
            params.append(since)
            sql += f" AND received_at > ${len(params)}"
        if site_id:
            params.append(site_id)
            sql += f" AND site_id = ${len(params)}"
        sql += " ORDER BY received_at ASC"
        pool = await self._pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(sql, *params)
        return [{
            "site_id": r["site_id"], "target": r["target"], "stage": r["stage"],
            "payload": json.loads(r["payload"]), "received_at": r["received_at"],
        } for r in rows]
