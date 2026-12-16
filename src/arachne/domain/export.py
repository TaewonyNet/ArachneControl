"""수집 데이터 내보내기 — payload 를 표(레코드)로 펴고 CSV 로 쓴다. 순수 함수(입출력 없음).

payload 모양은 수집 경로마다 다르다:
- 사이트 등록·extract: `{"items": [{"field": "text", "value": …}, {"field": "href", …}, …]}` —
  필드가 요소마다 같은 순서로 반복된다 → 같은 필드가 다시 나오면 다음 레코드.
- v1 스크립트: `{"ranking": [{…}, {…}]}` 같은 레코드 목록.
- 그 밖: payload 자체를 한 레코드로.
"""
from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from typing import Any

META_COLUMNS = ("received_at", "target", "source")
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def payload_records(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """payload → 레코드(열 이름 → 값) 목록."""
    items = payload.get("items")
    if isinstance(items, list) and all(isinstance(i, dict) and "field" in i for i in items):
        records: list[dict[str, Any]] = []
        cur: dict[str, Any] = {}
        for i in items:
            field = str(i["field"])
            if field in cur:
                records.append(cur)
                cur = {}
            cur[field] = i.get("value")
        if cur:
            records.append(cur)
        return records
    for v in payload.values():
        if isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            return [dict(x) for x in v]
    flat = {k: v for k, v in payload.items() if k != "source" and not isinstance(v, (list, dict))}
    return [flat] if flat else []


def table_rows(collections: Iterable[dict[str, Any]]) -> tuple[list[str], list[dict[str, Any]]]:
    """수집 행들 → (열 목록, 표 행들). 각 레코드에 시각·사이트·출처(site=사이트 등록 수집, extract=추출)."""
    columns: list[str] = list(META_COLUMNS)
    rows: list[dict[str, Any]] = []
    for c in collections:
        payload = c.get("payload") or {}
        meta = {"received_at": c.get("received_at"), "target": c.get("target"),
                "source": payload.get("source") or "site"}
        for rec in payload_records(payload):
            for k in rec:
                if k not in columns:
                    columns.append(k)
            rows.append({**meta, **rec})
    return columns, rows


def safe_cell(value: Any) -> str:
    """CSV 칸 값. 스프레드시트가 수식으로 실행하지 않게 =,+,-,@ 등으로 시작하면 ' 를 붙인다."""
    if value is None:
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)  # 숫자(음수 포함)는 수식이 아니다
    text = str(value)
    return "'" + text if text.startswith(_FORMULA_PREFIXES) else text


def rows_to_csv(columns: list[str], rows: list[dict[str, Any]]) -> str:
    """UTF-8 BOM(엑셀에서 한글이 깨지지 않게) + 헤더 + 행."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(columns)
    for r in rows:
        w.writerow([safe_cell(r.get(c)) for c in columns])
    return "﻿" + buf.getvalue()
