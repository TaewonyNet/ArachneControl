"""GT-calib: 라이브 교정 한 사이클을 실브라우저로 검증 (specs/17).

loader 주입 → 2초 폴링 연결 → ① 서버 trial 명령 실행 ② 클릭-픽 → 결과 즉시 회신 →
세션에 반영. 서버가 페이지를 실시간 제어하고 결과를 즉시 본다는 핵심을 증명.
"""
from __future__ import annotations

import time

import httpx


def _wait_session_result(api_base: str, op: str, timeout: float = 16.0) -> dict:
    """세션에 last_result가 채워질 때까지 폴링."""
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        last = httpx.get(f"{api_base}/agent/session?op={op}", timeout=5).json()
        if last.get("last_result"):
            return last
        time.sleep(0.5)
    return last


def test_calib_trial_collect_via_polling_GT_calib(
    api_base: str, fixture_url: str, browser_page
) -> None:
    """GT-calib: 서버가 trial 명령 투입 → loader가 폴링으로 받아 실행 → 결과 회신·세션 반영."""
    op = httpx.post(f"{api_base}/agent/operators", json={"label": "calib"}, timeout=5).json()["op_id"]

    with browser_page() as page:
        page.goto(fixture_url, wait_until="load")
        page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op}")

        # 서버(UI 역할)가 셀렉터 시도 명령 투입 → loader가 2초 폴링으로 수신·실행
        httpx.post(f"{api_base}/agent/trial?op={op}",
                   json={"selector": 'li a[href*="/view/"]', "fields": ["text", "href"]}, timeout=5)

        sess = _wait_session_result(api_base, op)

    assert sess.get("connected") is True, "loader 폴링 연결이 안 됨"
    res = sess["last_result"]
    assert res["selector"] == 'li a[href*="/view/"]'
    items = res["payload"]["items"]
    hrefs = [it["value"] for it in items if it.get("field") == "href"]
    assert len(hrefs) == 10, f"trial 결과 view 링크 10건이어야. 실측={len(hrefs)}"
    # 교정 히스토리에도 남아야(실수집과 분리)
    assert len(sess["trials"]) >= 1


def test_calib_typed_action_extract_GT_action(
    api_base: str, fixture_url: str, browser_page
) -> None:
    """GT-action: 서버가 타입 extract 액션 투입 → loader가 폴링으로 실행 → 행위 검증(count) 회신."""
    op = httpx.post(f"{api_base}/agent/operators", json={"label": "act"}, timeout=5).json()["op_id"]

    with browser_page() as page:
        page.goto(fixture_url, wait_until="load")
        page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op}")
        httpx.get(f"{api_base}/agent/session?op={op}", timeout=5)  # 어드민 활성 → 폴링 유지
        httpx.post(f"{api_base}/agent/action?op={op}", json={
            "action": "extract", "selector": 'li a[href*="/view/"]', "fields": ["text", "href"]}, timeout=5)
        sess = _wait_session_result(api_base, op)

    assert sess.get("last_result"), "액션 결과 미회신"
    verify = sess["last_result"]["verify"]
    assert verify["count"] == 10, f"extract 행위 검증 count=10이어야. 실측={verify.get('count')}"


def test_calib_swipe_sliding_list_GT_action(api_base: str, browser_page) -> None:
    """GT-action: swipe 액션이 가로 슬라이딩 리스트를 넘긴다(scroll_delta>0) + extract 전체."""
    import socket
    import threading
    from functools import partial
    from http.server import HTTPServer, SimpleHTTPRequestHandler
    from pathlib import Path

    fixtures = str(Path(__file__).parent / "fixtures")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    httpd = HTTPServer(("127.0.0.1", port), partial(SimpleHTTPRequestHandler, directory=fixtures))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        op = httpx.post(f"{api_base}/agent/operators", json={"label": "swipe"}, timeout=5).json()["op_id"]
        with browser_page() as page:
            page.goto(f"http://127.0.0.1:{port}/carousel.html", wait_until="load")
            page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op}")
            httpx.get(f"{api_base}/agent/session?op={op}", timeout=5)
            httpx.post(f"{api_base}/agent/action?op={op}", json={
                "action": "swipe", "selector": "#rail", "direction": "left", "times": 3}, timeout=5)
            sess = _wait_session_result(api_base, op)
        v = sess["last_result"]["verify"]
        assert v["scroll_delta"] > 0, f"슬라이딩 리스트가 넘어가지 않음. scroll_delta={v.get('scroll_delta')}"
    finally:
        httpd.shutdown()


def test_calib_click_pick_GT_calib(
    api_base: str, fixture_url: str, browser_page
) -> None:
    """GT-calib: 클릭-픽 모드 → 페이지 요소 클릭 → 셀렉터 자동 → 즉시 수집 회신."""
    op = httpx.post(f"{api_base}/agent/operators", json={"label": "pick"}, timeout=5).json()["op_id"]

    with browser_page() as page:
        page.goto(fixture_url, wait_until="load")
        page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op}")

        # 클릭-픽 모드 ON → loader가 폴링으로 받아 클릭 리스너 장착
        httpx.post(f"{api_base}/agent/pick?op={op}", json={"on": True}, timeout=5)
        time.sleep(3.0)  # 폴링(2초) + 장착 여유

        # 사용자가 기사 링크를 클릭(네비게이션은 loader가 preventDefault)
        page.click('li a[href*="/view/"]', timeout=5000)

        sess = _wait_session_result(api_base, op)

    assert sess.get("last_result") is not None, "클릭-픽 결과가 회신되지 않음"
    res = sess["last_result"]
    assert res["selector"], "클릭 요소의 셀렉터가 자동 생성돼야"
    assert len(res["payload"]["items"]) >= 1, "클릭-픽 수집 결과가 비어있음"
