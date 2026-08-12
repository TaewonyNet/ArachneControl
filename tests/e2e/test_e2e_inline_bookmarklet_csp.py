"""인라인 북마크릿(D-csp-script-src)의 실제 한계 + 실패 가시화 검증.

로컬 `script-src 'self'`(외부 도메인 전면 차단) 목업 사이트로, 실 서비스 사이트를
자동화로 건드리지 않고 다음을 결정적으로 검증한다:

1. 단문형 북마크릿(`<script src=Arachne로더>`) — script-src가 막아 아예 연결 안 됨.
   로더 코드 자체가 못 뜨니 스스로 알릴 수 없어, 북마크릿 바깥의 워치독이
   `window.__arachneV2Loaded` 미달 시 `alert()`로 사용자에게 알린다.
2. 인라인 북마크릿(로더 전체를 본문에 직접 실행) — **최초 로더 실행 자체는 성공**
   (`window.__arachneV2Loaded`로 확인)하지만, 로더가 이후 커맨드 수신에 쓰는
   `doPoll()`/`loadCommandProgram()`도 여전히 **외부 origin `<script src>` JSONP**라
   같은 script-src에 걸려 **연결(polling)까지는 안 된다.** 즉 인라인 북마크릿은
   "로더가 뜨는 것"까지만 해결하고 "서버와 통신하는 것"은 해결하지 못한다 — 반쪽 우회.
   이 경우는 로더가 실행 중이므로 `doPoll()`이 연속 실패를 세어 화면 배너로 알린다.
"""
from __future__ import annotations

import time

import httpx

from arachne.api.v1.identity import _build_bookmarklet, _build_bookmarklet_inline
from fixtures.strict_csp_site import serve  # tests/e2e on sys.path


def _new_op(api_base: str, label: str) -> str:
    return httpx.post(f"{api_base}/agent/operators", json={"label": label}, timeout=5).json()["op_id"]


def _strip_js_prefix(bookmarklet: str) -> str:
    assert bookmarklet.startswith("javascript:")
    return bookmarklet[len("javascript:"):]


def test_short_bookmarklet_blocked_and_alerts_GT_csp_inline(api_base: str, browser_page) -> None:
    """GT-csp-inline: script-src 'self' 사이트에서 단문형 북마크릿은 연결 안 되고, 워치독이 alert로 알린다."""
    op = _new_op(api_base, "strict-csp-short")
    code = _strip_js_prefix(_build_bookmarklet(op, api_base))
    with serve() as site:
        with browser_page() as page:
            dialogs: list[str] = []
            page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))

            page.goto(f"{site}/page", wait_until="load")
            page.evaluate(code)
            time.sleep(3)
            s = httpx.get(f"{api_base}/agent/session?op={op}", timeout=5).json()
            assert s.get("connected") is False, f"단문형이 막혀야 하는데 연결됨: {s}"

            page.wait_for_timeout(2000)  # 워치독 setTimeout(4000ms) 만료 대기
            assert any("Arachne 로더 연결 실패" in m for m in dialogs), \
                f"로더 미기동 워치독 alert 미발생: {dialogs}"


def test_inline_bookmarklet_loads_but_polling_blocked_and_shows_banner_GT_csp_inline(
    api_base: str, browser_page,
) -> None:
    """GT-csp-inline: 인라인 북마크릿 — 로더 실행(우회 성공)은 되지만 폴링(우회 실패)은 안 되고,
    실패가 화면 배너로 가시화된다.

    connected=True로 나온다면 인라인 북마크릿이 실제로 완전한 해법이란 뜻이니 오히려 좋은
    소식이다 — 하지만 doPoll()이 여전히 외부 <script src> JSONP인 이상 이론적으로는 막혀야
    한다(D-csp-script-src의 알려진 한계).
    """
    op = _new_op(api_base, "strict-csp-inline")
    code = _strip_js_prefix(_build_bookmarklet_inline(op, api_base))
    with serve() as site:
        with browser_page() as page:
            page.goto(f"{site}/page", wait_until="load")
            page.evaluate(code)

            # 로더 자체는 실행됐는지(=인라인 실행이 CSP를 우회했는지) 먼저 확인.
            loaded = page.evaluate("() => window.__arachneV2Loaded === true")
            assert loaded is True, "인라인 실행 자체가 실패 — script-src와 무관하게 실행돼야 하는데 안 됨"

            time.sleep(3)
            s = httpx.get(f"{api_base}/agent/session?op={op}", timeout=5).json()
            assert s.get("connected") is False, (
                f"예상과 다름: 폴링(JSONP)까지 script-src를 우회해 연결됨 — {s} "
                "(doPoll의 <script src> 방식이 바뀌었거나, 이 CSP가 예상과 다르게 평가됨)"
            )

            # POLL_FAIL_BANNER_THRESHOLD(3회)만큼 실패할 시간(POLL_FAST=2s 간격) 대기 후 배너 확인.
            page.wait_for_selector("#__arachne_connfail", timeout=15000)
