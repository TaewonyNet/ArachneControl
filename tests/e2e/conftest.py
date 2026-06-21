"""E2E 공통 헬퍼/픽스처 — 각 함수 단일 책임.

한 사이클(브라우저 → loader 주입 → 수집 → 적재)을 단계별로 검증하기 위한 최소 인프라.
"""
from __future__ import annotations

import json
import socket
import sqlite3
import threading
import time
from collections.abc import Iterator
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

import httpx
import pytest
import uvicorn

from arachne.config import settings

FIXTURES_DIR = Path(__file__).parent / "fixtures"

# 픽스처 타겟의 수집 스크립트(랭킹 추출) — docs/80 SCENARIO-5 셀렉터
RANK_SCRIPT = (
    "const items=[...document.querySelectorAll('li a[href*=\"/view/\"]')]"
    ".map((a,i)=>{const li=a.closest('li'); const m=(li?li.textContent:'').match(/\\d+/);"
    " return {rank: m?+m[0]:i+1, title:a.innerText.trim(), url:a.href};});"
    " return {ranking: items};"
)


def _free_port() -> int:
    """사용 가능한 TCP 포트 1개 반환(단일 책임)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_http(url: str, timeout: float = 10.0) -> None:
    """url이 200을 줄 때까지 대기(단일 책임)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=1.0).status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.1)
    raise TimeoutError(f"서버 미기동: {url}")


def read_collections(db_path: str, op_id: str) -> list[dict]:
    """주어진 op_id의 collections 행을 payload 파싱해 반환(단일 책임)."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT * FROM collections WHERE op_id = ?", (op_id,)).fetchall()
    finally:
        conn.close()
    out: list[dict] = []
    for r in rows:
        d = dict(r)
        if isinstance(d.get("payload"), str):
            try:
                d["payload"] = json.loads(d["payload"])
            except Exception:
                pass
        out.append(d)
    return out


@pytest.fixture(scope="module")
def db_path(tmp_path_factory: pytest.TempPathFactory) -> str:
    """E2E 전용 임시 SQLite 경로(단일 책임)."""
    return str(tmp_path_factory.mktemp("e2e") / "e2e.db")


@pytest.fixture(scope="module")
def api_base(db_path: str) -> Iterator[str]:
    """우리 FastAPI 앱을 uvicorn 스레드로 기동(lifespan=워커 포함). base_url 반환."""
    # 앱이 lifespan에서 읽으므로 기동 전에 settings 구성
    settings.DB_URL = f"sqlite:///{db_path}"
    settings.ALLOW_ORIGINS = ["*"]
    settings.TARGETS = {
        "127.0.0.1": {"version": 1, "script": RANK_SCRIPT,
                      "actions": [{"type": "scroll", "args": {"to": "bottom"}}],
                      # v2 커맨드 런타임: collect 커맨드 발행 설정(specs/16)
                      "collect": {"selector": "li a[href*=\"/view/\"]",
                                  "fields": ["text", "href"]}}
    }
    from arachne.main import app  # settings 구성 후 import

    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # 비메인 스레드 → 시그널 핸들러 비활성
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    _wait_http(f"{base}/health")
    yield base

    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="module")
def fixture_url() -> Iterator[str]:
    """nate형 랭킹 픽스처를 로컬 HTTP로 서빙. 페이지 URL 반환(hostname=127.0.0.1)."""
    port = _free_port()
    handler = partial(SimpleHTTPRequestHandler, directory=str(FIXTURES_DIR))
    httpd = HTTPServer(("127.0.0.1", port), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}/nate_rank.html"
    httpd.shutdown()


@pytest.fixture(scope="module")
def browser_page():
    """헤드리스 chromium 페이지 팩토리(단일 책임). 컨텍스트 매니저로 page 제공."""
    from contextlib import contextmanager

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True,
                                    args=["--no-sandbox", "--disable-dev-shm-usage"])

        @contextmanager
        def _page():
            page = browser.new_page()
            try:
                yield page
            finally:
                page.close()

        yield _page
        browser.close()
