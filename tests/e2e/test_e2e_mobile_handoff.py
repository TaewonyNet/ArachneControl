"""GT-mobile-handoff: 연결된 대상 탭이 모바일 크기 창을 열고 연결을 그 창으로 넘긴다.

관리 화면이 연 창은 대상과 출처가 달라 로더를 넣을 수 없고, 팝업엔 북마크바도 없어 북마크릿을
누를 수 없다. 그래서 `/agent/mobile` → 대상 탭에 버튼 → 사용자 클릭(팝업 차단 회피) → 같은 출처
모바일 창에 로더 주입 → 원래 탭은 폴링 중단. 이후 교정 명령은 모바일 창에서 실행돼야 한다.
"""
from __future__ import annotations

import time

import httpx


def _wait_result(api_base: str, op: str, pred, timeout: float = 16.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        last = httpx.get(f"{api_base}/agent/session?op={op}", timeout=5).json()
        res = last.get("last_result") or {}
        if pred(res):
            return last
        time.sleep(0.4)
    return last


def test_mobile_window_handoff_GT_mobile_handoff(api_base: str, fixture_url: str, browser_page) -> None:
    """GT-mobile-handoff: 버튼 클릭 → 390×844 창 + 로더 주입 → 원래 탭 폴링 중단 → 명령은 새 창에서 실행."""
    op = httpx.post(f"{api_base}/agent/operators", json={"label": "mobile"}, timeout=5).json()["op_id"]

    with browser_page() as page:
        page.goto(fixture_url, wait_until="load")
        page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op}")
        httpx.get(f"{api_base}/agent/session?op={op}", timeout=5)  # 어드민 활성 → fast 폴링

        r = httpx.post(f"{api_base}/agent/mobile?op={op}", json={"width": 390, "height": 844}, timeout=5)
        assert r.status_code == 200
        btn = page.wait_for_selector("#__arachne_mobile", timeout=10000)
        assert "390×844" in btn.inner_text()

        with page.expect_popup() as pop:
            btn.click()
        mobile = pop.value
        mobile.wait_for_load_state("load")
        mobile.wait_for_function("window.__arachneV2Loaded === true", timeout=10000)
        assert mobile.evaluate("window.innerWidth") <= 400, "모바일 폭으로 열리지 않음"

        sess = _wait_result(api_base, op, lambda res: (res.get("verify") or {}).get("stage") == "handed_off")
        assert (sess["last_result"]["verify"] or {}).get("ok") is True
        assert "넘겼습니다" in page.inner_text("#__arachne_notice")

        # 이후 교정 명령은 모바일 창이 받아 실행(원래 탭은 폴링 중단 → 하이라이트 없음)
        httpx.post(f"{api_base}/agent/trial?op={op}",
                   json={"selector": 'li a[href*="/view/"]', "fields": ["text"]}, timeout=5)
        sess = _wait_result(api_base, op, lambda res: res.get("selector") == 'li a[href*="/view/"]')
        assert sess["last_result"]["selector"] == 'li a[href*="/view/"]'
        marked = "Array.from(document.querySelectorAll('li a')).filter(e => e.style.outline).length"
        assert mobile.evaluate(marked) == 10, "모바일 창에서 명령이 실행되지 않음"
        assert page.evaluate(marked) == 0, "원래 탭이 아직 명령을 받고 있음(폴링 미중단)"
