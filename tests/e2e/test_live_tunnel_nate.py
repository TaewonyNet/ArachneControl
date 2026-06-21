"""실 네이트 수집 자동화 (live) — 서버 + cloudflared 터널 + 실 m.news.nate.com.

게이트 제외(@pytest.mark.live). 수동 실행:  uv run pytest -m live -q
요구: cloudflared 설치 + 네트워크 + nate 접근. 공개 URL로만 PNA 차단을 우회한다.
"""
from __future__ import annotations

import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

from arachne.config import settings

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from tunnel import open_quick_tunnel  # noqa: E402


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait(url: str, timeout: float = 60.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=5).status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(1.5)
    return False


def _req(method: str, url: str, **kw):
    """공개 트런넬 대상 요청 — 신선한 hostname의 DNS/연결 일시 실패에 재시도."""
    last: Exception | None = None
    for _ in range(8):
        try:
            return httpx.request(method, url, timeout=15, **kw)
        except Exception as e:  # ConnectError(DNS/네트워크) 일시
            last = e
            time.sleep(2.0)
    raise last  # type: ignore[misc]


@pytest.mark.live
def test_live_nate_collect_via_tunnel(tmp_path, browser_page):
    """GT-real-tunnel(live): 서버→cloudflared 공개URL→실 네이트 로더 주입→extract→데이터.

    공개 URL이라야 Private Network Access를 우회해 실 https 사이트에 붙는다.
    """
    import shutil
    if shutil.which("cloudflared") is None:
        pytest.skip("cloudflared 미설치 — 터널 자동화 skip")

    # 1) 서버(프록시 헤더 신뢰 → base_url이 공개 https로 잡힘)
    settings.DB_URL = f"sqlite:///{tmp_path / 'live.db'}"
    settings.ALLOW_ORIGINS = ["*"]
    settings.TARGETS = {}
    from arachne.main import app

    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port,
                            log_level="warning", forwarded_allow_ips="*")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    assert _wait(f"http://127.0.0.1:{port}/health", timeout=15), "로컬 서버 미기동"

    # 2) cloudflared quick tunnel → 공개 https URL
    proc, pub = open_quick_tunnel(port, timeout=45)
    try:
        assert _wait(f"{pub}/health", timeout=60), f"공개 터널 미연결: {pub}"

        # 3) 공개 URL로 operator 발급(북마크릿이 공개 URL 로더를 가리킴)
        op = _req("POST", f"{pub}/agent/operators", json={"label": "live-tunnel"}).json()["op_id"]

        # 4) 실 네이트에 로더 주입(공개→공개라 PNA 차단 없음) → extract 액션
        with browser_page() as page:
            page.goto("https://m.news.nate.com/section?mid=m01",
                      wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2500)
            page.add_script_tag(url=f"{pub}/agent/loader.v2.js?op={op}")
            page.wait_for_timeout(1500)
            assert page.evaluate("typeof window._aaq") == "object", "로더 미주입(PNA/CSP 차단?)"

            _req("GET", f"{pub}/agent/session?op={op}")
            _req("POST", f"{pub}/agent/action?op={op}", json={
                "action": "extract", "selector": 'a[href*="/view/"]',
                "fields": ["text", "href"]})

            verify = None
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                s = _req("GET", f"{pub}/agent/session?op={op}").json()
                if s.get("last_result"):
                    verify = s["last_result"].get("verify")
                    break
                time.sleep(0.7)

        assert verify is not None, "extract 결과 미회신"
        assert verify["count"] > 0, f"실 네이트 기사 추출 0건. verify={verify}"
    finally:
        proc.terminate()
        server.should_exit = True
        th.join(timeout=5)
