"""GT-frame-*: frame_extract 액션 실브라우저 검증 (specs/22).

같은 출처 상세 URL을 숨김 iframe으로 로드해 추출하되, 최상위 문서는 이동하지 않는다
(→ 로더/교정 세션 비단절). cross-origin은 클라이언트에서 즉시 거부, iframe은 1회성 제거.
"""
from __future__ import annotations

import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import httpx


def _origin(url: str) -> str:
    p = urlparse(url)
    return f"{p.scheme}://{p.netloc}"


def _new_op(api_base: str, label: str) -> str:
    return httpx.post(f"{api_base}/agent/operators", json={"label": label}, timeout=5).json()["op_id"]


def _wait_result(api_base: str, op: str, timeout: float = 16.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        last = httpx.get(f"{api_base}/agent/session?op={op}", timeout=5).json()
        if last.get("last_result"):
            return last
        time.sleep(0.4)
    return last


def _wait_connected(api_base: str, op: str, timeout: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        s = httpx.get(f"{api_base}/agent/session?op={op}", timeout=5).json()
        if s.get("connected") is True:
            return True
        time.sleep(0.4)
    return False


def test_frame_same_origin_extract_GT_frame_same_origin(
    api_base: str, fixture_url: str, browser_page
) -> None:
    """GT-frame-same-origin: 같은 출처 상세 URL을 iframe으로 로드 → contentDocument 추출 회신(ok, count>0)."""
    op = _new_op(api_base, "frame-same")
    detail = _origin(fixture_url) + "/frame_detail.html"
    with browser_page() as page:
        page.goto(fixture_url, wait_until="load")
        page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op}")
        httpx.get(f"{api_base}/agent/session?op={op}", timeout=5)  # 어드민 활성 → 폴링 유지
        httpx.post(f"{api_base}/agent/action?op={op}", json={
            "action": "frame_extract", "url": detail, "selector": ".item", "fields": ["text"],
            "wait_ms": 6000}, timeout=5)
        sess = _wait_result(api_base, op)
        # 없는 상세 페이지(404)는 "성공 0건"이 아니라 실패로 알린다.
        missing = _origin(fixture_url) + "/no_such_detail.html"
        httpx.post(f"{api_base}/agent/action?op={op}", json={
            "action": "frame_extract", "url": missing, "selector": ".item", "fields": ["text"],
            "wait_ms": 6000}, timeout=5)
        deadline = time.monotonic() + 16
        miss: dict = {}
        while time.monotonic() < deadline:
            miss = httpx.get(f"{api_base}/agent/session?op={op}", timeout=5).json().get("last_result", {}).get("verify") or {}
            if miss.get("url") == missing:
                break
            time.sleep(0.4)

    verify = sess.get("last_result", {}).get("verify")
    assert verify is not None, "frame_extract 결과 미회신"
    assert verify["ok"] is True, f"same-origin 추출 실패: {verify}"
    assert verify["count"] == 3, f"상세 .item 3건 추출이어야. 실측={verify.get('count')}"
    assert miss.get("ok") is False and miss.get("error") == "http_404", f"404 페이지를 실패로 알려야: {miss}"


def test_frame_cross_origin_client_block_GT_frame_cross_origin_block(
    api_base: str, browser_page
) -> None:
    """GT-frame-cross-origin-block: 다른 출처 URL → 클라이언트 즉시 거부(ok:false, cross_origin_blocked).

    페이지를 TARGETS 미등록 hostname(127.0.0.2)로 띄워 자가수집을 배제 → 서버는 op의 origin을
    모르므로 통과하고, 클라이언트 origin 검증이 차단하는 경로를 격리 검증(서버측 422는 통합테스트).
    """
    class _P(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = b"<!DOCTYPE html><html><body><h1>list</h1></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a) -> None:
            return

    host = "127.0.0.2"
    with socket.socket() as s:
        s.bind((host, 0))
        port = s.getsockname()[1]
    httpd = ThreadingHTTPServer((host, port), _P)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    cross = "http://127.0.0.1:1/evil.html"  # 다른 host = 다른 origin(로드 시도 없이 즉시 거부)
    try:
        op = _new_op(api_base, "frame-x")
        with browser_page() as page:
            page.goto(f"http://{host}:{port}/", wait_until="load")
            page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op}")
            httpx.get(f"{api_base}/agent/session?op={op}", timeout=5)
            httpx.post(f"{api_base}/agent/action?op={op}", json={
                "action": "frame_extract", "url": cross, "selector": ".item", "fields": ["text"]}, timeout=5)
            sess = _wait_result(api_base, op)
    finally:
        httpd.shutdown()

    verify = sess.get("last_result", {}).get("verify")
    assert verify is not None, "frame_extract 거부 결과 미회신"
    assert verify["ok"] is False, f"cross-origin인데 성공 처리됨: {verify}"
    assert verify["error"] == "cross_origin_blocked", f"거부 사유 불일치: {verify}"


def test_frame_timeout_GT_frame_timeout(api_base: str, browser_page) -> None:
    """GT-frame-timeout: 로드가 wait_ms 안에 끝나지 않으면 ok:false, error:timeout."""
    class _H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path.startswith("/slow"):
                time.sleep(3.0)  # wait_ms(800)보다 김 → iframe onload 지연
            body = b"<!DOCTYPE html><html><body><p class='item'>ok</p></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a) -> None:  # 로그 억제
            return

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    httpd = ThreadingHTTPServer(("127.0.0.1", port), _H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    origin = f"http://127.0.0.1:{port}"
    try:
        op = _new_op(api_base, "frame-timeout")
        with browser_page() as page:
            page.goto(f"{origin}/", wait_until="load")  # 즉시 응답(/slow 아님)
            page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op}")
            httpx.get(f"{api_base}/agent/session?op={op}", timeout=5)
            httpx.post(f"{api_base}/agent/action?op={op}", json={
                "action": "frame_extract", "url": f"{origin}/slow", "selector": ".item",
                "fields": ["text"], "wait_ms": 800}, timeout=5)
            sess = _wait_result(api_base, op, timeout=12.0)
    finally:
        httpd.shutdown()

    verify = sess.get("last_result", {}).get("verify")
    assert verify is not None, "frame_extract 타임아웃 결과 미회신"
    assert verify["ok"] is False, f"타임아웃인데 성공 처리됨: {verify}"
    assert verify["error"] == "timeout", f"타임아웃 사유 불일치: {verify}"


def test_frame_extract_keeps_session_alive_GT_frame_session_alive(
    api_base: str, fixture_url: str, browser_page
) -> None:
    """GT-frame-session-alive: frame_extract 전후로 세션 connected가 true로 유지(핵심 계약 — 세션 비단절).

    click 실제 내비게이션과 달리 최상위 문서가 이동하지 않으므로 로더가 언로드되지 않는다.
    """
    op = _new_op(api_base, "frame-alive")
    detail = _origin(fixture_url) + "/frame_detail.html"
    with browser_page() as page:
        page.goto(fixture_url, wait_until="load")
        page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op}")
        before = _wait_connected(api_base, op)          # 폴링 연결 확립
        httpx.post(f"{api_base}/agent/action?op={op}", json={
            "action": "frame_extract", "url": detail, "selector": ".item", "fields": ["text"],
            "wait_ms": 6000}, timeout=5)
        sess = _wait_result(api_base, op)
        time.sleep(2.5)                                  # 폴링 한 주기 더 경과
        after = httpx.get(f"{api_base}/agent/session?op={op}", timeout=5).json().get("connected")

    assert before is True, "frame_extract 전 폴링 연결이 안 됨"
    assert sess.get("last_result", {}).get("verify", {}).get("ok") is True, "frame_extract 추출 실패"
    assert after is True, "frame_extract 후 세션이 끊김 — 핵심 계약(세션 비단절) 위반"
