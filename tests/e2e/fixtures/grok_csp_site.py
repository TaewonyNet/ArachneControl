"""grok.com CSP 프로파일을 흉내낸 로컬 목업 사이트 (`fetch_image` 청크 업로드 검증용).

목적: 실 grok.com 계정/터널 없이, 실측된 CSP 특성 — `connect-src`는 자기 출처로
제한하지만 `img-src`는 스킴 와일드카드로 열려 있는 조합 — 을 로컬에서 결정적으로
재현한다. 이 조합에서만 `<img src>` GET 비콘 우회가 실제로 필요/유효함을 증명할 수
있다(`connect-src`가 이미 열려 있으면 일반 fetch POST로도 될 일이라 비콘의 존재
이유가 검증되지 않는다).

Arachne 서버는 다른 포트(=다른 출처)에서 뜨므로, 이 사이트 CSP는 Arachne 출처로의
`fetch()`/XHR을 막고(connect-src 'self'), `<img>` 로드는 스킴 기준으로 허용한다.
"""
from __future__ import annotations

import secrets
import socket
import threading
import time
from contextlib import contextmanager
from typing import Iterator

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, Response
from starlette.routing import Route

# 매 테스트 실행마다 고정 — 서빙한 바이트와 재조립된 바이트를 비교하는 기준값.
FAKE_IMAGE_BYTES = b"\xff\xd8\xff\xe0grok-csp-mock-image" + secrets.token_bytes(64_000)


def _make_app(api_origin: str) -> Starlette:
    csp = (
        "default-src 'self'; "
        f"script-src 'self' {api_origin}; "
        "connect-src 'self'; "
        "img-src 'self' http: https: data:"
    )

    async def _page(request: Request) -> HTMLResponse:
        html = '<!doctype html><meta charset=utf-8><title>csp-grok-mock</title>\n<img id="target" src="/fake.jpg">'
        return HTMLResponse(html, headers={"Content-Security-Policy": csp})

    async def _image(request: Request) -> Response:
        return Response(FAKE_IMAGE_BYTES, media_type="image/jpeg")

    return Starlette(routes=[
        Route("/page", _page, methods=["GET"]),
        Route("/fake.jpg", _image, methods=["GET"]),
    ])


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def serve(api_origin: str) -> Iterator[str]:
    """CSP 목업 사이트를 로컬에 기동하고 base_url(http://127.0.0.1:PORT) 반환.

    api_origin: Arachne 서버 출처(예: http://127.0.0.1:8000) — script-src에 명시
    허용해야 loader.v2.js 주입이 CSP에 막히지 않는다.
    """
    port = _free_port()
    config = uvicorn.Config(_make_app(api_origin), host="127.0.0.1", port=port, log_level="warning")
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
