"""매우 엄격한 CSP(script-src 'self') 로컬 목업 사이트 — 인라인 북마크릿 검증용.

목적: `D-csp-script-src`의 인라인 북마크릿이 "초기 로더 실행"은 우회해도, 로더가
이후 폴링/커맨드 로딩에 쓰는 `<script src>` JSONP(`doPoll`/`loadCommandProgram`/
`handleSync`)까지 우회하는지는 별개 질문이다 — 그 JSONP도 여전히 외부 origin
`<script>` 태그라 같은 script-src에 걸린다. 실 사이트(github.com 등)를 자동화로
직접 건드리지 않고, 우리가 만든 로컬 사이트로 이 가설을 결정적으로 검증한다.

앞서 검증한 "script-src에 Arachne origin을 명시 허용한 CSP"(외부 <script src> 로더 주입
자체는 성공 전제) 케이스와의 차이: 여기는 `script-src 'self'`로 외부 도메인을 전혀
허용하지 않는다 — github.com류 "자기 CDN만" 패턴의 극단형.
"""
from __future__ import annotations

import socket
import threading
import time
from contextlib import contextmanager
from typing import Iterator

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse
from starlette.routing import Route

_CSP = "default-src 'none'; script-src 'self'; connect-src 'self'; img-src 'self' https: data:"


async def _page(request: Request) -> HTMLResponse:
    html = '<!doctype html><meta charset=utf-8><title>strict-csp-mock</title>\n<body></body>'
    return HTMLResponse(html, headers={"Content-Security-Policy": _CSP})


def _make_app() -> Starlette:
    return Starlette(routes=[Route("/page", _page, methods=["GET"])])


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def serve() -> Iterator[str]:
    """엄격 CSP 목업 사이트를 로컬에 기동하고 base_url 반환."""
    port = _free_port()
    config = uvicorn.Config(_make_app(), host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base}/page", timeout=2).status_code == 200:
                break
        except Exception:
            time.sleep(0.2)
    try:
        yield base
    finally:
        server.should_exit = True
        th.join(timeout=5)
