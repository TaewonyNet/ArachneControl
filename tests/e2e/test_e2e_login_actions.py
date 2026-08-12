"""로컬 가짜 사이트 통합 E2E — 로그인 게이트 + 전체 액션 + run_recipe (GT-login·GT-mcp).

외부 실사이트 의존 없이, 로컬 서버를 띄워 Arachne가
  ① 로그인(세션 게이트) 통과 후 보호 데이터에 접근하고
  ② click/drag/scroll/hover/wait/swipe/type/extract 전 액션을 실 브라우저에서 제어하며
  ③ MCP run_recipe 도구가 그 파이프로 데이터를 수집
하는지 결정적으로 검증한다. (localhost→localhost라 PNA 무관.)
"""
from __future__ import annotations

import asyncio
import threading
import time
from typing import Any, Coroutine, TypeVar

import httpx

from arachne.adapters.mcp import tools as mcp_tools
from arachne.adapters.store.sqlite_repo import SqliteCollectionRepository
from arachne.config import settings
from arachne.domain import mcp_policy
from fixtures.login_site import ITEM_COUNT, serve  # tests/e2e on sys.path (pytest prepend)

_T = TypeVar("_T")


def _run_async(coro: Coroutine[Any, Any, _T]) -> _T:
    """코루틴을 별도 스레드의 새 루프에서 실행.

    browser_page(module-scope)가 Playwright sync 루프를 메인 스레드에 점유하므로
    여기서 asyncio.run을 쓰면 'already running loop'로 실패한다 → 격리 스레드에서 구동.
    """
    box: dict[str, Any] = {}

    def _runner() -> None:
        loop = asyncio.new_event_loop()
        try:
            box["v"] = loop.run_until_complete(coro)
        except Exception as e:  # noqa: BLE001
            box["e"] = e
        finally:
            loop.close()

    t = threading.Thread(target=_runner)
    t.start()
    t.join()
    if "e" in box:
        raise box["e"]
    return box["v"]


def _new_op(api_base: str, label: str) -> str:
    return httpx.post(f"{api_base}/agent/operators", json={"label": label}, timeout=5).json()["op_id"]


def _login_and_inject(page, site: str, api_base: str, op: str) -> None:
    """가짜 사이트에 로그인(쿠키 발급) → 보호 페이지 진입 → Arachne 로더 주입."""
    page.goto(f"{site}/login", wait_until="load")
    page.click("#submit")                       # 폼 제출 → 303 → /app (쿠키 설정)
    page.wait_for_url("**/app", timeout=5000)
    # 세션 게이트 통과 증명: 보호 목록이 실제로 렌더됨
    assert page.locator(".item").count() == ITEM_COUNT, "로그인 후 보호 데이터 미노출(세션 게이트 실패)"
    page.add_script_tag(url=f"{api_base}/agent/loader.v2.js?op={op}")
    httpx.get(f"{api_base}/agent/session?op={op}", timeout=5)  # 어드민 활성 → 폴링 유지


def _wait_action(api_base: str, op: str, action: str, timeout: float = 14.0) -> dict:
    """세션 last_result.action == action 이 될 때까지 폴링(각 액션 결과를 구분 회수)."""
    deadline = time.monotonic() + timeout
    s: dict = {}
    while time.monotonic() < deadline:
        s = httpx.get(f"{api_base}/agent/session?op={op}", timeout=5).json()
        lr = s.get("last_result")
        if lr and lr.get("action") == action:
            return lr
        time.sleep(0.4)
    raise AssertionError(f"'{action}' 액션 결과 미회신. last={s.get('last_result')}")


def _send(api_base: str, op: str, spec: dict) -> None:
    r = httpx.post(f"{api_base}/agent/action?op={op}", json=spec, timeout=5)
    assert r.status_code == 200, f"액션 투입 실패: {spec} → {r.status_code} {r.text}"


def test_login_gated_all_actions_GT_login(api_base: str, browser_page) -> None:
    """GT-login: 로그인 후 9개 액션을 실 브라우저에서 제어하고 각 행위 검증 신호를 확인.

    click(dom 변화)·hover(하위 노출)·scroll(스크롤+노드)·drag(이동)·swipe(가로 스크롤)·
    wait(충족)·type(입력+Enter 전송, "챗봇" 응답 렌더까지 확인)·
    extract(세션 게이트된 목록 N건)를 개별로 단언한다.
    """
    op = _new_op(api_base, "login-actions")
    with serve() as site:
        with browser_page() as page:
            _login_and_inject(page, site, api_base, op)

            # 1) click → DOM 변화
            _send(api_base, op, {"action": "click", "selector": "#load-more"})
            v = _wait_action(api_base, op, "click")["verify"]
            assert v["found"] >= 1 and v["dom_delta"] > 0, f"click 변형 미검증: {v}"

            # 2) hover → 하위 노드 노출
            _send(api_base, op, {"action": "hover", "selector": "#menu"})
            v = _wait_action(api_base, op, "hover")["verify"]
            assert v["found"] == 1 and v["child_delta"] > 0, f"hover 하위노출 미검증: {v}"

            # 3) scroll → 스크롤 발생
            _send(api_base, op, {"action": "scroll", "by": 800})
            v = _wait_action(api_base, op, "scroll")["verify"]
            assert v["scroll_delta"] > 0, f"scroll 미발생: {v}"

            # 4) drag → 요소 위치 이동
            _send(api_base, op, {"action": "drag", "from_sel": "#draggable", "to_sel": "#dropzone"})
            v = _wait_action(api_base, op, "drag")["verify"]
            assert v["moved"] > 0 and v["dropped"] is True, f"drag 이동 미검증: {v}"

            # 5) swipe → 가로 슬라이딩 리스트 스크롤
            _send(api_base, op, {"action": "swipe", "selector": "#carousel", "direction": "left", "times": 2})
            v = _wait_action(api_base, op, "swipe")["verify"]
            assert v["scroll_delta"] > 0 and v["times"] == 2, f"swipe 가로스크롤 미검증: {v}"

            # 6) wait → 충족
            _send(api_base, op, {"action": "wait", "ms": 200})
            v = _wait_action(api_base, op, "wait")["verify"]
            assert v["satisfied"] is True, f"wait 미충족: {v}"

            # 7) extract → 세션 게이트된 목록 정확히 N건
            _send(api_base, op, {"action": "extract", "selector": ".item", "fields": ["text", "href"]})
            v = _wait_action(api_base, op, "extract")["verify"]
            assert v["count"] == ITEM_COUNT, f"extract 게이트 목록 {ITEM_COUNT}건이어야. 실측={v.get('count')}"

            # 8) type → 텍스트 입력 + Enter 전송 → 가짜 챗봇이 #out에 응답 렌더
            _send(api_base, op, {"action": "type", "selector": "#q", "text": "안녕 그록", "submit": True})
            v = _wait_action(api_base, op, "type")["verify"]
            assert v["found"] == 1 and v["submitted"] is True, f"type 입력/전송 미검증: {v}"

            # 9) extract로 응답 확인 — 서버가 넣은 텍스트가 실제로 페이지 상태에 반영됐는지
            #    (네이티브 value setter가 controlled-input 흉내 로직을 실제로 통과했는지 증명).
            #    직전 action이 "type"이라 _wait_action이 이 새 extract 결과를 정확히 구분해 기다린다
            #    (동일 action명이 연속되면 이전 결과를 오탐할 수 있어 순서를 의도적으로 이렇게 둔다).
            _send(api_base, op, {"action": "extract", "selector": "#out .reply", "fields": ["text"]})
            v = _wait_action(api_base, op, "extract")["verify"]
            assert v["count"] == 1 and v["sample"][0]["value"] == "안녕 그록", f"type→응답 왕복 미검증: {v}"


def test_run_recipe_login_gated_GT_mcp(api_base: str, browser_page, monkeypatch) -> None:
    """GT-mcp: MCP run_recipe 도구가 로그인 게이트된 로컬 사이트를 제어해 목록을 수집.

    저장된 레시피(변형 click → extract)를 run_recipe로 발행 → 실 브라우저가 실행 →
    세션 게이트 통과한 .item N건을 추출. allowlist 통과 경로까지 함께 탄다.
    """
    host = "127.0.0.1"
    monkeypatch.setattr(mcp_policy, "MCP_HOST_ALLOWLIST", frozenset({host}))
    repo = SqliteCollectionRepository(settings.DB_URL)

    async def _seed() -> str:
        site_id = await repo.resolve_site(host)
        assert site_id, "site_id 매핑 실패"
        await repo.save_recipe(
            recipe_id="rcp_login", site_id=site_id, host=host, name="login-수집",
            steps=[
                {"action": "click", "selector": "#load-more"},
                {"action": "extract", "selector": ".item", "fields": ["text", "href"]},
            ],
            extract=None, op_id="op_seed",
        )
        return site_id

    _run_async(_seed())

    op = _new_op(api_base, "recipe-run")
    with serve() as site:
        with browser_page() as page:
            _login_and_inject(page, site, api_base, op)

            # MCP 도구로 레시피 실행(인프로세스 — 서버와 동일 SESSIONS 싱글톤)
            res = _run_async(mcp_tools.run_recipe(op, "rcp_login", repo=repo))
            assert res["enqueued"] == 2, f"레시피 step 발행 수 불일치: {res}"

            # 로더가 레시피를 실행 → 세션 게이트된 목록 추출 회수
            deadline = time.monotonic() + 16
            extract = None
            while time.monotonic() < deadline:
                s = httpx.get(f"{api_base}/agent/session?op={op}", timeout=5).json()
                if s.get("last_extract"):
                    extract = s["last_extract"]
                    break
                time.sleep(0.5)

    assert extract is not None, "run_recipe 후 extract 결과 미회신"
    assert extract["verify"]["count"] == ITEM_COUNT, \
        f"run_recipe 추출 {ITEM_COUNT}건이어야. 실측={extract['verify'].get('count')}"
