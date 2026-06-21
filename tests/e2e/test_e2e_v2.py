"""GT-E2E-v2: v2 커맨드 런타임 한 사이클을 단계별로 검증(각 함수 1역할).

v1과 차이: 서버가 단일 script를 발행하지 않는다. 대신
  ① 북마크릿이 loader.v2.js(인터프리터)만 로드(불변)
  ② 인터프리터가 서버에서 commands.js(타입 커맨드 시퀀스)를 CORS-free 자가 로드
  ③ collect 커맨드 → DOM 추출 → CORS-free 비콘으로 서버 적재
"무엇을·언제·어떤 값"은 전부 서버 커맨드가 지시(specs/16).
"""
from __future__ import annotations

import time

import httpx

from conftest import read_collections


# 1) loader.v2.js 정적 서빙 — op 템플릿 주입 없음(클라가 자기 src에서 파싱) ----
def test_e2e_v2_01_interpreter_served(api_base: str) -> None:
    """GT-E2E-v2[1]: loader.v2.js가 빌드 산출물 그대로 서빙되고 op를 주입하지 않는다."""
    op = "op_TEMPLATEPROBE"
    r = httpx.get(f"{api_base}/agent/loader.v2.js?op={op}", timeout=5)
    assert r.status_code == 200
    assert "application/javascript" in r.headers["content-type"]
    body = r.text
    # 인터프리터 본체 확인
    assert "dispatchCommand" in body and "_aaq" in body
    # v2 설계: 서버는 op를 본문에 주입하지 않는다(클라가 currentScript.src에서 파싱)
    assert op not in body, "loader.v2.js에 op가 템플릿 주입됨 — v2 설계 위반"


# 2) commands.js — 서버 검증 커맨드 시퀀스 발행 ----------------------------
def test_e2e_v2_02_command_program_emitted(api_base: str) -> None:
    """GT-E2E-v2[2]: GET /agent/commands.js → 픽스처 타겟의 collect 커맨드를 _aaq에 push."""
    r = httpx.get(
        f"{api_base}/agent/commands.js?op=op_x&target=127.0.0.1", timeout=5
    )
    assert r.status_code == 200
    assert "application/javascript" in r.headers["content-type"]
    body = r.text
    assert "window._aaq.push(" in body, "커맨드를 _aaq에 push하지 않음"
    assert '"collect"' in body, "collect 커맨드 미발행"
    assert "/view/" in body, "타겟 collect 셀렉터 미반영"


# 3) 미등록 타겟 — 빈(안전) 커맨드 프로그램 ------------------------------
def test_e2e_v2_03_unknown_target_emits_no_command(api_base: str) -> None:
    """GT-E2E-v2[3]: 미등록 타겟은 collect 커맨드를 발행하지 않는다(화이트리스트)."""
    r = httpx.get(
        f"{api_base}/agent/commands.js?op=op_x&target=evil.example.com", timeout=5
    )
    assert r.status_code == 200
    assert "_aaq.push(" not in r.text, "미등록 타겟에 커맨드 발행됨(우회)"


# 4) 풀 라운드트립: loader.v2.js 주입 → 자가 구동 collect → DB 적재 --------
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


# 5) sync 커맨드 — JSONP 델타 pull → site_id별 localStorage 누적(브라우저) ----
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
