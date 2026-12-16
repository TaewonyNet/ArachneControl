"""GT-E2E-v2: v2 커맨드 런타임 한 사이클을 단계별로 검증(각 함수 1역할).

v1과 차이: 서버가 단일 script를 발행하지 않는다. 대신
  ① 북마크릿이 loader.v2.js(인터프리터)만 로드(불변)
  ② 인터프리터가 서버에서 commands.js(타입 커맨드 시퀀스)를 CORS-free 자가 로드
  ③ collect 커맨드 → DOM 추출 → CORS-free 비콘으로 서버 적재
"무엇을·언제·어떤 값"은 전부 서버 커맨드가 지시(specs/16).

브라우저가 필요한 왕복만 여기 둔다. loader.v2.js 서빙·commands.js 발행(등록/미등록 타겟)은
tests/integration(test_identity·test_calibrate)이 맡는다.
"""
from __future__ import annotations

import time

import httpx

from conftest import read_collections


# 풀 라운드트립: loader.v2.js 주입 → 자가 구동 collect → DB 적재 --------
def test_e2e_v2_04_full_roundtrip_command_collect_stored(
    api_base: str, fixture_url: str, browser_page, db_path: str
) -> None:
    """GT-E2E-v2[4]: 인터프리터만 주입 → 서버 커맨드로 수집 → DB stored.

    북마크릿(loader.v2.js)만 로드하면 인터프리터가 commands.js를 자가 로드하고
    collect 커맨드를 실행해 추출 결과를 서버에 적재한다(서버 제어 모델 증명).
    """
    op_id = httpx.post(
        f"{api_base}/agent/operators", json={"label": "v2rt"}, timeout=5
    ).json()["op_id"]

    with browser_page() as page:
        page.goto(fixture_url, wait_until="load")
        # 북마크릿 동작 모사: 인터프리터만 주입(이후 전부 서버 커맨드가 제어)
        page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op_id}")

        # 자가구동 체인(commands.js → collect → 비콘 → upsert → worker) 완료 폴링
        deadline = time.monotonic() + 20.0
        rec = None
        while time.monotonic() < deadline:
            recs = read_collections(db_path, op_id)
            rec = next((r for r in recs if r.get("status") == "stored"), None)
            if rec:
                break
            time.sleep(0.3)

    assert rec is not None, "v2 커맨드 수집이 적재되지 않음(사이클 끊김)"
    assert rec["status"] == "stored", f"worker 적재 미완: status={rec.get('status')}"
    items = rec["payload"].get("items", [])
    assert items, "collect payload.items 비어있음"
    hrefs = [it["value"] for it in items if it.get("field") == "href"]
    assert len(hrefs) == 10, f"view 링크 10건이어야. 실측={len(hrefs)}"
    assert all("/view/" in (h or "") for h in hrefs), "view 링크 외 항목 혼입"


# sync 커맨드 — JSONP 델타 pull → site_id별 localStorage 누적(브라우저) ----
def test_e2e_v2_05_sync_command_accumulates_localstorage_GT_sync(
    api_base: str, fixture_url: str, browser_page, db_path: str
) -> None:
    """GT-sync: 서버에 적재된 뒤 sync 커맨드 → 인터프리터가 델타를 받아
    site_id별 localStorage array 에 누적한다(specs/16 §7 클라 경로)."""
    op_id = httpx.post(
        f"{api_base}/agent/operators", json={"label": "v2sync"}, timeout=5
    ).json()["op_id"]

    with browser_page() as page:
        page.goto(fixture_url, wait_until="load")
        page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op_id}")

        # 자가구동 collect 적재 완료까지 대기
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if any(r.get("status") == "stored" for r in read_collections(db_path, op_id)):
                break
            time.sleep(0.3)

        # sync 커맨드 푸시(cursor 없음 → 전체 델타)
        page.evaluate("() => window._aaq.push({cmd: 'sync', cursor: ''})")

        # JSONP 비동기 → localStorage 누적 폴링
        deadline = time.monotonic() + 10.0
        site_keys: list[str] = []
        accumulated: list = []
        while time.monotonic() < deadline:
            site_keys = page.evaluate(
                "() => Object.keys(localStorage).filter(k => k.indexOf('arachne_site_') === 0)"
            )
            if site_keys:
                accumulated = page.evaluate(
                    f"() => JSON.parse(localStorage.getItem('{site_keys[0]}'))"
                )
                if accumulated:
                    break
            time.sleep(0.3)

        assert site_keys, "sync 후 site_id별 localStorage 키가 생성되지 않음"
        assert isinstance(accumulated, list) and len(accumulated) >= 1, (
            "델타가 localStorage에 누적되지 않음"
        )
