"""실 네이트 '최근뉴스' 상위 10개 — 북마크릿 하나로 자동 수집 (live).

게이트 제외(@pytest.mark.live). 수동 실행:  uv run pytest -m live tests/e2e/test_live_nate_bookmarklet.py -s
요구: cloudflared 설치 + 네트워크 + nate 접근.

흐름(사용자 클릭 1회 = 북마크릿 1개):
  북마크릿(loader.v2.js?op= 주입) → 로더가 commands.js 자가로드 → 서버가 op/타깃 설정으로
  collect 커맨드 발행(news.nate.com) → 로더가 최근뉴스 목록 추출 → /collect 비콘 적재.
별도 조작(POST /agent/action 등) 없이 **북마크릿 클릭만으로** 상위 10개가 수집됨을 검증한다.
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

NATE_HOST = "m.news.nate.com"
NATE_RECENT = "https://m.news.nate.com/section?mid=m01"   # 모바일 최신 뉴스 섹션
LIST_SELECTOR = 'a[href*="/view/"]'   # 네이트 기사 링크 패턴(실측: 프로브 47건)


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
    """신선한 tunnel hostname의 DNS/연결 일시 실패에 재시도."""
    last: Exception | None = None
    for _ in range(10):
        try:
            return httpx.request(method, url, timeout=15, **kw)
        except Exception as e:
            last = e
            time.sleep(2.0)
    raise last  # type: ignore[misc]


def _top10(items: list[dict]) -> list[dict]:
    """flat [{field,value}] (요소별 text→href 순) → 중복 제거한 (title,url) 상위 10건."""
    arts: list[dict] = []
    for i in range(0, len(items) - 1, 2):
        a, b = items[i], items[i + 1]
        if a.get("field") == "text" and b.get("field") == "href":
            title = (a.get("value") or "").strip()
            url = b.get("value") or ""
            if title and "/view/" in url:
                arts.append({"title": title[:60], "url": url})
    seen: set[str] = set()
    top: list[dict] = []
    for art in arts:
        if art["url"] in seen:
            continue
        seen.add(art["url"])
        top.append(art)
        if len(top) == 10:
            break
    return top


@pytest.mark.live
def test_live_nate_recent_top10_via_bookmarklet(tmp_path, browser_page):
    """GT-real-bookmarklet(live): 북마크릿 1개 → 실 네이트 최신뉴스 상위 10개 URL 확보 →
    전면(전체화면) iframe 하나로 10개 상세를 차례로 이동하며 각 기사 본문 획득(세션 비단절)."""
    import shutil
    if shutil.which("cloudflared") is None:
        pytest.skip("cloudflared 미설치 — 터널 자동화 skip")

    # 1) 서버 — TARGETS에 news.nate.com collect 설정(북마크릿만으로 commands.js가 collect 발행)
    settings.DB_URL = f"sqlite:///{tmp_path / 'live_bm.db'}"
    settings.ALLOW_ORIGINS = ["*"]
    settings.TARGETS = {
        NATE_HOST: {"collect": {"selector": LIST_SELECTOR, "fields": ["text", "href"]}}
    }
    from arachne.main import app
    from arachne.api.v1.identity import _build_bookmarklet

    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port,
                            log_level="warning", forwarded_allow_ips="*")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    assert _wait(f"http://127.0.0.1:{port}/health", timeout=15), "로컬 서버 미기동"

    # 2) cloudflared quick tunnel → 공개 https URL(PNA 우회)
    proc, pub = open_quick_tunnel(port, timeout=45)
    top: list[dict] = []
    tour: dict | None = None
    got: list[dict] = []
    still: bool | None = None
    try:
        assert _wait(f"{pub}/health", timeout=60), f"공개 터널 미연결: {pub}"

        # 3) op 발급 + '설치본별 북마크릿' 생성(공개 URL 로더를 가리킴)
        op = _req("POST", f"{pub}/agent/operators", json={"label": "nate-bm"}).json()["op_id"]
        bookmarklet = _build_bookmarklet(op, pub)          # javascript:(...)(); — 실제 북마크릿
        assert bookmarklet.startswith("javascript:") and f"?op={op}" in bookmarklet
        code = bookmarklet[len("javascript:"):]            # 클릭 시 실행되는 코드

        # 4) 실 최근뉴스 목록에서 '북마크릿 클릭'(코드 실행) — 이후 조작 없음
        with browser_page() as page:
            page.goto(NATE_RECENT, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2500)
            page.evaluate(code)                            # ← 북마크릿 1회 실행
            # 북마크릿은 loader.v2.js를 비동기 <script>로 주입 — 로드·실행 완료를 대기.
            try:
                page.wait_for_function("() => typeof window._aaq !== 'undefined'", timeout=10000)
            except Exception:
                pass
            assert page.evaluate("typeof window._aaq") == "object", "북마크릿 주입 실패(PNA/CSP?)"

            # 5) 자가발행 collect(commands.js)로 목록 상위 10개 URL 확보(추가조작 없음)
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                rows = _req("GET", f"{pub}/api/v1/collections?op={op}").json().get("collections", [])
                items = (rows[0].get("payload") or {}).get("items") if rows else None
                if items:
                    top = _top10(items)
                    if len(top) >= 10:
                        break
                time.sleep(1.5)
            assert len(top) == 10, f"목록 상위 10개 URL 확보 실패. 실측={len(top)}"

            # 6) 전면(전체화면) iframe 순회 — 서버가 frame_tour 발행 → 로더가 iframe 하나로
            #    10개 상세를 차례로 이동하며 각 기사 본문(h1) 획득. 최상위 문서 불변(세션 비단절).
            tour_urls = [a["url"] for a in top]
            _req("POST", f"{pub}/agent/action?op={op}", json={
                "action": "frame_tour", "urls": tour_urls, "selector": "h1", "fields": ["text"],
                "dwell_ms": 800, "wait_ms": 8000})
            deadline = time.monotonic() + 90     # 10 * (load+dwell) 여유
            while time.monotonic() < deadline:
                lr = _req("GET", f"{pub}/agent/session?op={op}").json().get("last_result") or {}
                if lr.get("action") == "frame_tour" and (lr.get("verify") or {}).get("done"):
                    tour = lr["verify"]
                    if tour.get("done", 0) >= len(tour_urls):
                        break
                time.sleep(1.5)
            # 순회 후에도 최상위 세션 유지(iframe 내부 이동뿐 → 로더 언로드 없음)
            still = _req("GET", f"{pub}/agent/session?op={op}").json().get("connected")

        # 7) 검토 출력 — 전면 iframe으로 차례로 획득한 10개 기사 본문(제목)
        got = [r for r in ((tour or {}).get("results") or []) if r.get("ok") and r.get("items")]
        print(f"\n=== 실 {NATE_HOST}: 전면 iframe 순회로 각 기사 본문 획득 (북마크릿 1회) ===")
        print(f"    목록 상위 {len(top)}개 → 순회 완료 {(tour or {}).get('done')}건 / 본문획득 {len(got)}건 · 순회후 connected={still}")
        for i, r in enumerate(((tour or {}).get("results") or []), 1):
            title = (r["items"][0].get("value") or "").strip()[:56] if r.get("items") else ""
            mark = "✓" if r.get("ok") and title else "·"
            print(f"  {i:2}{mark} {title or r.get('error','')}")
            print(f"       {r.get('url','')}")
    finally:
        proc.terminate()
        server.should_exit = True
        th.join(timeout=5)

    assert len(top) == 10, f"목록 상위 10개 URL 확보 실패. 실측={len(top)}"
    assert tour is not None and tour.get("done", 0) >= 10, f"전면 순회 10개 미완. tour={tour}"
    assert len(got) >= 8, f"기사 본문 획득 부족(≥8 기대). 실측={len(got)}/10"
    assert still is True, "순회 후 세션 끊김 — 최상위 문서 이동이 없어야(핵심 계약 위반)"
