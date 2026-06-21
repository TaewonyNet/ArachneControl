"""GT-E2E: 한 수집 사이클을 단계별 단위 테스트로 검증(각 함수 1역할).

브라우저 → loader 주입 → register → payload → script(랭킹 추출) → collect → 적재(stored).
단계별로 쪼개어, 어디서 끊겼는지 즉시 드러나게 한다.
"""
from __future__ import annotations

import time
from pathlib import Path

import httpx

from conftest import RANK_SCRIPT, read_collections


# 1) 서버 기동 -------------------------------------------------------------
def test_e2e_01_server_health(api_base: str) -> None:
    """GT-E2E[1]: 우리 앱(uvicorn+lifespan 워커)이 떠서 health 200."""
    r = httpx.get(f"{api_base}/health", timeout=5)
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


# 2) operator 발급 ---------------------------------------------------------
def test_e2e_02_operator_issue(api_base: str) -> None:
    """GT-E2E[2]: POST /agent/operators → op_id 발급."""
    r = httpx.post(f"{api_base}/agent/operators", json={"label": "e2e"}, timeout=5)
    assert r.status_code == 200
    assert r.json()["op_id"].startswith("op_")


# 3) loader가 올바른 origin으로 서빙 (하드코딩 버그 방지) -------------------
def test_e2e_03_loader_served_with_request_origin(api_base: str) -> None:
    """GT-E2E[3]: loader.js의 SERVER가 요청 origin(api_base)이어야 한다(localhost:8000 금지)."""
    r = httpx.get(f"{api_base}/agent/loader.js?op=op_x", timeout=5)
    assert r.status_code == 200
    assert "application/javascript" in r.headers["content-type"]
    assert api_base in r.text, "loader가 요청 origin을 주입하지 않음"
    assert "localhost:8000" not in r.text, "loader에 하드코딩 origin 잔존"


# 4) 픽스처 타겟에 payload 발행 -------------------------------------------
def test_e2e_04_payload_for_fixture_target(api_base: str) -> None:
    """GT-E2E[4]: GET /agent/payload?target=127.0.0.1 → 등록 스크립트 발행."""
    r = httpx.get(f"{api_base}/agent/payload?target=127.0.0.1", timeout=5)
    assert r.status_code == 200
    data = r.json()
    assert "ranking" in data["script"]
    assert data["collect_endpoint"] == "/api/v1/collect"


# 5) 추출 스크립트가 브라우저에서 랭킹을 뽑는다 (서버 왕복 없이 로직만) ----
def test_e2e_05_script_extracts_ranking_in_browser(browser_page) -> None:
    """GT-E2E[5]: RANK_SCRIPT를 실제 브라우저에서 실행 → 랭킹 10건 추출(광고 제외)."""
    html = (Path(__file__).parent / "fixtures" / "nate_rank.html").read_text(encoding="utf-8")
    with browser_page() as page:
        page.set_content(html)
        result = page.evaluate("() => { " + RANK_SCRIPT + " }")
    ranking = result["ranking"]
    assert len(ranking) == 10, f"기사 10건이어야(광고 제외). 실측={len(ranking)}"
    assert ranking[0]["rank"] == 1 and ranking[9]["rank"] == 10
    assert all("/view/" in item["url"] for item in ranking)
    assert all("광고" not in item["title"] for item in ranking)


# 6) 풀 라운드트립: loader 주입 → 수집 → DB 적재(stored) -------------------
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
