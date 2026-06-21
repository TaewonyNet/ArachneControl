"""로컬 통합 테스트용 '가짜 사이트' 서버 (로그인 게이트 + 전체 액션 대상).

목적: 외부 실사이트(네이트/유튜브) 의존 없이, 로컬에서 Arachne가
  로그인 → 세션 게이트된 데이터 제어·수집을 정상 수행하는지 결정적으로 검증한다.
  "로컬 가짜 사이트를 정상 제어·추출하면 실서버도 동작한다"는 검증 논리.

페이지는 loader.ts의 '행위 검증 신호'에 맞춰 상호작용을 제공한다:
  - click(#load-more)  → 노드 추가(dom_delta>0)
  - hover(#menu)       → 하위 노드 노출(child_delta>0)
  - scroll(by)         → 스크롤 + 지연노드(scroll_delta>0)
  - drag(#drag→#drop)  → 요소 위치 이동(moved>0)
  - swipe(.carousel)   → 가로 스크롤(scroll_delta>0)
  - wait               → satisfied
  - extract(.item)     → 세션 게이트된 목록 N건(count)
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
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from starlette.routing import Route

# 로그인 성공 시 발급하는 세션 쿠키 값(가짜 인증).
_SID = "fixture-session-xyz"
# 세션 게이트를 통과해야 보이는 정답 목록 건수.
ITEM_COUNT = 10

_LOGIN_HTML = """<!doctype html><meta charset=utf-8><title>로그인</title>
<form id="login" method="post" action="/login">
  <input name="username" value="tester">
  <input name="password" type="password" value="pw">
  <button id="submit" type="submit">로그인</button>
</form>"""


def _app_html() -> str:
    items = "\n".join(
        f'<li><a class="item" href="/view/{i}">기사 제목 {i}</a></li>'
        for i in range(ITEM_COUNT)
    )
    slides = "\n".join(
        f'<div class="slide" style="display:inline-block;width:280px;height:120px">슬라이드 {i}</div>'
        for i in range(8)
    )
    return f"""<!doctype html><meta charset=utf-8><title>app</title>
<style>
  #carousel{{width:300px;overflow-x:auto;white-space:nowrap;border:1px solid #ccc}}
  #draggable{{position:absolute;left:20px;top:400px;width:60px;height:60px;background:#3a3}}
  #dropzone{{position:absolute;left:300px;top:600px;width:120px;height:120px;background:#eee}}
  #spacer{{height:1600px}}
</style>
<h1>보호된 페이지</h1>
<button id="load-more">더 보기</button>
<nav id="menu">메뉴</nav>
<ul id="list">
{items}
</ul>
<div id="carousel">{slides}</div>
<div id="draggable">drag</div>
<div id="dropzone">drop</div>
<div id="spacer"></div>
<script>
  // click: 노드 추가 → dom_delta>0
  document.getElementById('load-more').addEventListener('click', function() {{
    var d = document.createElement('li');
    d.className = 'item-extra';
    d.textContent = '추가됨';
    document.getElementById('list').appendChild(d);
  }});
  // hover: 하위 노드 노출 → child_delta>0
  document.getElementById('menu').addEventListener('mouseover', function() {{
    if (this.dataset.open) return;
    this.dataset.open = '1';
    var a = document.createElement('a'); a.className = 'submenu'; a.textContent = '하위1';
    var b = document.createElement('a'); b.className = 'submenu'; b.textContent = '하위2';
    this.appendChild(a); this.appendChild(b);
  }});
  // scroll: 지연 노드 1개 추가 → new_nodes>0
  window.addEventListener('scroll', function() {{
    if (window._lazyDone) return;
    window._lazyDone = 1;
    var d = document.createElement('div'); d.className = 'lazy'; d.textContent = 'lazy';
    document.body.appendChild(d);
  }});
  // drag: 마우스 따라 위치 이동 → moved>0
  (function() {{
    var el = document.getElementById('draggable');
    var dragging = false;
    el.addEventListener('mousedown', function() {{ dragging = true; }});
    document.addEventListener('mousemove', function(e) {{
      if (dragging) {{ el.style.left = e.clientX + 'px'; el.style.top = e.clientY + 'px'; }}
    }});
    document.addEventListener('mouseup', function() {{ dragging = false; }});
  }})();
</script>"""


async def _login_get(request: Request) -> HTMLResponse:
    return HTMLResponse(_LOGIN_HTML)


async def _login_post(request: Request) -> RedirectResponse:
    # 가짜 인증: 폼 제출이면 세션 쿠키 발급(실제 자격검증 없음 — 테스트용).
    resp = RedirectResponse("/app", status_code=303)
    resp.set_cookie("sid", _SID)
    return resp


async def _app(request: Request) -> HTMLResponse | PlainTextResponse:
    # 세션 게이트: 쿠키 없으면 보호 데이터 미노출(401).
    if request.cookies.get("sid") != _SID:
        return PlainTextResponse("unauthorized", status_code=401)
    return HTMLResponse(_app_html())


def make_app() -> Starlette:
    return Starlette(routes=[
        Route("/login", _login_get, methods=["GET"]),
        Route("/login", _login_post, methods=["POST"]),
        Route("/app", _app, methods=["GET"]),
    ])


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def serve() -> Iterator[str]:
    """가짜 사이트를 로컬에 기동하고 base_url(http://127.0.0.1:PORT) 반환."""
    port = _free_port()
    config = uvicorn.Config(make_app(), host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base}/login", timeout=2).status_code == 200:
                break
        except Exception:
            time.sleep(0.2)
    try:
        yield base
    finally:
        server.should_exit = True
        th.join(timeout=5)
