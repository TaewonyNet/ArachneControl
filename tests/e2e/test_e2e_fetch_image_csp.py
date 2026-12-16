"""fetch_image 청크 업로드 E2E — CSP(connect-src 'self') 사이트 실 브라우저 재현 (GT-fetch-image).

grok.com 실측(`docs/00_ARCHITECTURE.md`, `adapters/blob_store.py` 참고)을 로컬에서
결정적으로 재현한다: 대상 페이지의 CSP가 Arachne 서버(다른 출처)로의 fetch()/XHR을
막아도(`connect-src 'self'`), `<img src>` GET 비콘(`img-src` 스킴 와일드카드)은
통과해 청크가 서버까지 도달하고 원본 바이트로 재조립되는지 확인한다.
"""
from __future__ import annotations

import time

import httpx

from fixtures.grok_csp_site import FAKE_IMAGE_BYTES, serve  # tests/e2e on sys.path


def _new_op(api_base: str, label: str) -> str:
    return httpx.post(f"{api_base}/agent/operators", json={"label": label}, timeout=5).json()["op_id"]


def _wait_action(api_base: str, op: str, action: str, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    s: dict = {}
    while time.monotonic() < deadline:
        s = httpx.get(f"{api_base}/agent/session?op={op}", timeout=5).json()
        lr = s.get("last_result")
        if lr and lr.get("action") == action:
            return lr
        time.sleep(0.4)
    raise AssertionError(f"'{action}' 액션 결과 미회신. last={s.get('last_result')}")


def test_fetch_image_chunk_upload_bypasses_connect_src_csp_GT_fetch_image(api_base: str, browser_page) -> None:
    """GT-fetch-image: connect-src 'self' CSP 사이트에서도 fetch_image가 실제로 이미지
    바이트를 서버까지 청크 업로드하는지 검증. 같은 페이지에서 Arachne 출처로의 직접
    fetch()는 CSP가 실제로 차단함을 먼저 확인해, img 비콘 경로가 우회책으로서
    유효함(재현이 가짜가 아님)을 증명한다.
    """
    op = _new_op(api_base, "fetch-image-csp")
    with serve(api_base) as site:
        with browser_page() as page:
            page.goto(f"{site}/page", wait_until="load")
            page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op}")
            httpx.get(f"{api_base}/agent/session?op={op}", timeout=5)

            # 사전 확인: CSP가 실제로 connect-src를 막는지(가짜 재현이 아님을 증명)
            blocked = page.evaluate(
                "(base) => fetch(base + '/health', {mode:'cors'})"
                ".then(() => 'not-blocked').catch(e => 'blocked:' + e.name)",
                api_base,
            )
            assert blocked.startswith("blocked"), f"CSP가 connect-src를 실제로 막지 않음(재현 무효): {blocked}"

            # fetch_image 액션 발행 → <img> GET 비콘 청크 업로드
            httpx.post(f"{api_base}/agent/action?op={op}",
                       json={"action": "fetch_image", "selector": "#target"}, timeout=5)
            v = _wait_action(api_base, op, "fetch_image")["verify"]
            assert v.get("ok") is True, f"fetch_image 실패: {v}"
            blob_id = v["blob_id"]

            down = httpx.get(f"{api_base}/agent/blob/{blob_id}?op={op}", timeout=5)
            assert down.status_code == 200, f"블롭 다운로드 실패: {down.status_code}"
            assert down.content == FAKE_IMAGE_BYTES, "재조립된 블롭이 원본 이미지와 불일치"

        # 관리 화면 "바이너리 업로드 결과": 헤더로 받아 object URL(blob:)로 보여 준다 — 주소에 토큰 없음
        with browser_page() as ui:
            ui.goto(f"{api_base}/ui", wait_until="load")
            ui.evaluate("([op, v]) => { _calibOp = op; renderBlobResult({action: 'fetch_image', verify: v}); }",
                        [op, {**v, "content_type": "image/png"}])
            ui.wait_for_selector("#blobPreview", state="attached")  # 교정 탭이 닫혀 있어 숨김 상태
            src = ui.get_attribute("#blobPreview", "src")
            href = ui.get_attribute("#blobDownload", "href")
            assert src.startswith("blob:") and href == src
            assert ui.evaluate("(u) => fetch(u).then(r => r.arrayBuffer()).then(b => b.byteLength)", src) == len(
                FAKE_IMAGE_BYTES)
