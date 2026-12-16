"""GT-E2E: v1 로더 한 사이클 — 브라우저 → loader 주입 → register → payload → script → collect → stored.

브라우저가 필요한 왕복만 여기 둔다. 각 HTTP 단계(health·operators·payload·loader origin)는
tests/integration(test_api·test_identity)이 맡는다 — docs/TESTING.md "한 동작은 한 층에서".
"""
from __future__ import annotations

import time

import httpx

from conftest import read_collections


# 풀 라운드트립: loader 주입 → 수집 → DB 적재(stored) -------------------
def test_e2e_06_full_roundtrip_collect_stored(api_base: str, fixture_url: str,
                                              browser_page, db_path: str) -> None:
    """GT-E2E[6]: 북마크릿처럼 loader 스크립트 주입 → 한 사이클 → DB에 ranking·stored."""
    op_id = httpx.post(f"{api_base}/agent/operators", json={"label": "rt"}, timeout=5).json()["op_id"]

    with browser_page() as page:
        page.goto(fixture_url, wait_until="load")
        # 북마크릿 동작 모사: 서버의 실제 loader.js를 <script src>로 주입
        page.add_script_tag(url=f"{api_base}/agent/loader.js?op={op_id}")

        # loader의 비동기 체인(register→payload→actions→collect→script→collect→worker) 완료 폴링
        deadline = time.monotonic() + 20.0
        script_rec = None
        while time.monotonic() < deadline:
            recs = read_collections(db_path, op_id)
            script_rec = next((r for r in recs if r.get("stage") == "script"), None)
            if script_rec and script_rec.get("status") == "stored":
                break
            time.sleep(0.3)

    assert script_rec is not None, "script 단계 수집 레코드가 적재되지 않음(사이클 끊김)"
    assert script_rec["status"] == "stored", f"worker 적재 미완: status={script_rec.get('status')}"
    ranking = script_rec["payload"].get("ranking", [])
    assert len(ranking) == 10, f"DB 적재 ranking 10건이어야. 실측={len(ranking)}"
    assert {r["rank"] for r in ranking} == set(range(1, 11))
