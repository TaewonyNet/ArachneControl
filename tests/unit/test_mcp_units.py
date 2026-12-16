"""GT-mcp-unit: MCP 에이전트 경로의 순수 로직 — 서버·브라우저 없이 확인한다.

통합(tests/integration/test_mcp_*)·e2e(GT-mcp-server)·실제 에이전트(scripts/agent_eval.py)가 같은 흐름을
위에서 확인하고, 여기서는 그 밑의 판단(Host 허용, 결과 대기, 연결 목록, 점유, 채점)을 하나씩 본다.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from arachne.domain import mcp_policy
from arachne.adapters.mcp.host_gate import allowed_hostnames, host_allowed
from arachne.adapters.mcp.tools import _Holder, await_action_result
from arachne.adapters.session_registry import CONNECTED_WINDOW_SECONDS, SessionRegistry

ROOT = Path(__file__).resolve().parents[2]


# --- Host 게이트(DNS-rebinding) ------------------------------------------------

def test_allowed_hostnames_adds_public_and_tunnel_hosts_GT_mcp_unit() -> None:
    """GT-mcp-unit: localhost 3종 + PUBLIC_URL·터널 주소의 호스트명(소문자). 빈 값은 무시."""
    names = allowed_hostnames(["https://Arachne.Example.com:8443/x", None, "", "https://a-b.trycloudflare.com"])
    assert names == {"127.0.0.1", "localhost", "::1", "arachne.example.com", "a-b.trycloudflare.com"}


@pytest.mark.parametrize(
    ("headers", "ok"),
    [
        ({"host": "127.0.0.1:8000"}, True),
        ({"host": "localhost"}, True),
        ({"host": "[::1]:8000"}, True),
        ({"host": "a-b.trycloudflare.com"}, True),
        ({"host": "a-b.trycloudflare.com", "origin": "https://a-b.trycloudflare.com"}, True),
        ({"host": "evil.example"}, False),                                       # 낯선 Host
        ({"host": "127.0.0.1:8000", "origin": "https://evil.example"}, False),   # rebinding 페이지
        ({}, False),                                                             # Host 없음
    ],
)
def test_host_allowed_checks_host_and_origin_GT_mcp_unit(headers: dict[str, str], ok: bool) -> None:
    """GT-mcp-unit: Host 가 목록에 있어야 하고, Origin 이 있으면 그것도 있어야 한다."""
    allowed = allowed_hostnames(["https://a-b.trycloudflare.com"])
    assert host_allowed(headers, allowed) is ok


# --- 결과 대기(action wait_s) ----------------------------------------------------

def test_await_action_result_returns_matching_result_GT_mcp_unit() -> None:
    """GT-mcp-unit: seq 뒤에 온 같은 이름의 결과를 돌려준다. 다른 액션의 늦은 회신은 건너뛴다."""
    reg = SessionRegistry()
    seq, _ = reg.result_since("op_a", 0)

    async def scenario() -> dict | None:
        async def tab() -> None:
            await asyncio.sleep(0.03)
            reg.set_result("op_a", {"action": "click", "verify": {"found": 1}})   # 앞 액션의 늦은 회신
            await asyncio.sleep(0.03)
            reg.set_result("op_a", {"action": "extract", "verify": {"count": 10}})

        task = asyncio.create_task(tab())
        res = await await_action_result(reg, "op_a", seq, "extract", timeout_s=2.0, step_s=0.01)
        await task
        return res

    res = asyncio.run(scenario())
    assert res == {"action": "extract", "verify": {"count": 10}}


def test_await_action_result_ignores_results_before_seq_GT_mcp_unit() -> None:
    """GT-mcp-unit: 보내기 전에 이미 있던 결과는 답이 아니다 → 시간 안에 새 결과가 없으면 None."""
    reg = SessionRegistry()
    reg.set_result("op_a", {"action": "extract", "verify": {"count": 5}})   # 이전 실행의 결과
    seq, _ = reg.result_since("op_a", 0)
    assert seq == 1
    res = asyncio.run(await_action_result(reg, "op_a", seq, "extract", timeout_s=0.05, step_s=0.01))
    assert res is None


# --- 연결 목록(list_sessions) -----------------------------------------------------

def test_connected_sessions_lists_recent_tabs_with_url_GT_mcp_unit() -> None:
    """GT-mcp-unit: 최근에 폴링한 탭만, 탭 주소와 함께, 가장 최근 것부터."""
    reg = SessionRegistry()
    reg.drain("op_old", "http://localhost:8000/tutorial/shop.html")
    reg.drain("op_new", "https://shop.example/list")
    reg.drain("op_gone")
    reg._sessions["op_old"].last_poll -= timedelta(seconds=5)
    reg._sessions["op_gone"].last_poll = datetime.now(timezone.utc) - timedelta(
        seconds=CONNECTED_WINDOW_SECONDS + 1)

    rows = reg.connected_sessions()
    assert [r["op"] for r in rows] == ["op_new", "op_old"]
    assert rows[0]["url"] == "https://shop.example/list"
    assert rows[1]["url"] == "http://localhost:8000/tutorial/shop.html"
    assert rows[1]["last_poll_age_s"] >= 5


def test_connected_sessions_keeps_last_url_when_poll_has_none_GT_mcp_unit() -> None:
    """GT-mcp-unit: 주소 없이 온 폴링(옛 로더)은 마지막으로 알던 주소를 지우지 않는다."""
    reg = SessionRegistry()
    reg.drain("op_a", "http://localhost:8000/tutorial/shop.html")
    reg.drain("op_a")
    assert reg.connected_sessions()[0]["url"] == "http://localhost:8000/tutorial/shop.html"


# --- 점유(holds) ------------------------------------------------------------------

def test_holder_holds_until_disconnect_or_ttl_GT_mcp_unit(monkeypatch: pytest.MonkeyPatch) -> None:
    """GT-mcp-unit: connect 하면 점유(로더 빠른 폴링 유지), disconnect·TTL 이 지나면 해제."""
    clock = [1000.0]
    monkeypatch.setattr("arachne.adapters.mcp.tools.time.monotonic", lambda: clock[0])
    h = _Holder()
    assert h.holds("op_a") is False
    h.connect("op_a")
    assert h.holds("op_a") is True
    clock[0] += mcp_policy.MCP_OP_TTL_S + 1
    assert h.holds("op_a") is False
    h.connect("op_a")
    h.disconnect("op_a")
    assert h.holds("op_a") is False


# --- 실제 에이전트 평가(scripts/agent_eval.py) 의 채점 ------------------------------

def _agent_eval():
    spec = importlib.util.spec_from_file_location("agent_eval", ROOT / "scripts" / "agent_eval.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["agent_eval"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_agent_eval_grade_and_summarize_GT_mcp_unit() -> None:
    """GT-mcp-unit: 상품 10개가 다 있어야 통과, 대화 기록에서 호출 순서·도구 오류·턴·비용을 뽑는다."""
    ev = _agent_eval()
    full = "\n".join(f"{i}. {n}" for i, n in enumerate(ev.EXPECTED, 1))
    assert ev.grade(full) == []
    assert ev.grade(full.replace("가죽 필통", "")) == ["가죽 필통"]

    def tool_use(name: str, spec: dict | None = None) -> str:
        inp = {"op": "op_a", **({"spec": spec} if spec else {})}
        return json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": f"mcp__arachne__{name}", "input": inp}]}})

    stream = "\n".join([
        "not json",
        tool_use("list_sessions"),
        tool_use("action", {"action": "click", "selector": "#more"}),
        json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "is_error": True}]}}),
        tool_use("action", {"action": "extract", "selector": "a.name"}),
        json.dumps({"type": "result", "result": full, "num_turns": 7, "total_cost_usd": 0.12}),
    ])
    s = ev.summarize(stream)
    assert s["calls"] == ["list_sessions", "action:click", "action:extract"]
    assert s["errors"] == 1
    assert (s["turns"], s["cost_usd"]) == (7, 0.12)
    assert ev.grade(s["answer"]) == []


@pytest.mark.parametrize(("raw", "host", "ok"), [
    ("localhost,127.0.0.1,::1", "localhost", True),
    ("localhost,127.0.0.1,::1", "LOCALHOST", True),      # 대소문자 무시
    ("localhost,127.0.0.1,::1", "::1", True),
    (" shop.example.com , localhost ", "shop.example.com", True),
    ("localhost", "evil.example.com", False),
    ("", "localhost", False),                            # 빈 설정 = 전부 거부
    ("localhost", None, False),                          # host 모름 = 거부
])
def test_mcp_host_allowlist_setting_GT_mcp_unit(raw: str, host: str | None, ok: bool) -> None:
    """GT-mcp-unit: 설정 MCP_HOST_ALLOWLIST 해석과 판정."""
    from arachne.domain.mcp_policy import host_allowed as policy_allowed, parse_hosts
    assert policy_allowed(host, parse_hosts(raw)) is ok


def test_idle_tab_stays_connected_between_slow_polls_GT_mcp_unit() -> None:
    """GT-mcp-unit: 관리 화면 없는 탭은 20초(POLL_SLOW)마다 폴링한다 — 폴링 사이에 '끊김'으로 보이면 안 된다."""
    poll_slow_s = 20.0
    src = (ROOT / "src/arachne/client/ts/loader.ts").read_text(encoding="utf-8")
    assert "var POLL_SLOW = 20000;" in src, "느린 폴링 간격이 바뀌면 연결 판정 창도 다시 맞출 것"
    assert CONNECTED_WINDOW_SECONDS >= poll_slow_s * 1.25
    reg = SessionRegistry()
    reg.drain("op_idle", "http://localhost:8000/tutorial/shop.html")
    reg._sessions["op_idle"].last_poll = datetime.now(timezone.utc) - timedelta(seconds=poll_slow_s + 2)
    assert [r["op"] for r in reg.connected_sessions()] == ["op_idle"]
