# -*- coding: utf-8 -*-
"""MCP 도구 인터페이스 구현.

S0 스펙에 맞추어 저장된 레시피를 조회하고 실행하며 결과를 조회하는 도구를 제공합니다.
"""
import asyncio
import threading
import time
from typing import Any, List, Dict
from urllib.parse import urlparse

from arachne.domain import mcp_policy
from arachne.config import settings
from arachne.domain.mcp_policy import host_allowed, parse_hosts
from arachne.domain.actions import StepsError, frame_origin_violation, parse_action, parse_steps
from arachne.adapters.session_registry import SESSIONS


def _host_ok(host: str | None) -> bool:
    """코드 고정 목록 + 설정 `MCP_HOST_ALLOWLIST`(기본: 내 컴퓨터 주소) 로 호스트를 검사."""
    return host_allowed(host, parse_hosts(settings.MCP_HOST_ALLOWLIST))


class MCPPolicyError(Exception):
    """MCP 정책 위반 시 발생하는 예외."""
    pass


class _Holder:
    """MCP가 점유한 활성 세션(동시성·rate·TTL 강제). 인메모리·프로세스 단일."""

    def __init__(self) -> None:
        self._lock: threading.Lock = threading.Lock()
        # op -> {connected_at, last_action_at, host}
        self._active: dict[str, dict[str, Any]] = {}

    def _sweep_expired(self) -> None:
        """TTL 만료 슬롯 제거(락 보유 가정).

        connect만 하고 action을 안 부른 채 방치된 좀비가 동시성 상한(MCP_MAX_CONCURRENT)을
        영구 점유해 정당한 새 연결을 거부(DoS)하는 것을 막는다.
        """
        now = time.monotonic()
        for op in list(self._active.keys()):
            if now - self._active[op]["connected_at"] > mcp_policy.MCP_OP_TTL_S:
                del self._active[op]

    def connect(self, op: str, host: str | None = None) -> None:
        with self._lock:
            self._sweep_expired()                       # ← 좀비 슬롯 청소(상한 오염 방지)
            if op in self._active:                      # 재연결은 갱신(상한 미증가)
                self._active[op]["connected_at"] = time.monotonic()
                if host is not None:
                    self._active[op]["host"] = host
                return
            if len(self._active) >= mcp_policy.MCP_MAX_CONCURRENT:   # ← S3 팬아웃 차단
                raise MCPPolicyError(f"동시 세션 상한 초과({mcp_policy.MCP_MAX_CONCURRENT})")
            # last_action_at=None: 아직 액션 없음. 0.0으로 두면 time.monotonic()이 작은
            # 갓 부팅한 호스트(CI 러너 등, uptime < MIN_INTERVAL)에서 첫 액션까지 거부된다.
            self._active[op] = {"connected_at": time.monotonic(), "last_action_at": None, "host": host}

    def gate_action(self, op: str) -> None:
        with self._lock:
            s = self._active.get(op)
            if s is None:
                raise MCPPolicyError("미연결 op(connect 먼저)")
            now = time.monotonic()
            if now - s["connected_at"] > mcp_policy.MCP_OP_TTL_S:    # ← TTL 만료
                del self._active[op]
                raise MCPPolicyError("세션 만료(TTL)")
            # host가 connect 시 바인딩됐으면 allowlist 강제(가드 누적, specs/18 §1).
            # 미바인딩(None)이면 S1 기본 계약(동시성·rate·TTL·화이트리스트)만 적용.
            host = s.get("host")
            if host is not None and not _host_ok(host):
                raise MCPPolicyError(f"host 비허용: {host}")
            last = s["last_action_at"]
            if last is not None and now - last < mcp_policy.MCP_ACTION_MIN_INTERVAL_S:  # ← rate
                raise MCPPolicyError(
                    f"rate-limit: 액션 사이 {mcp_policy.MCP_ACTION_MIN_INTERVAL_S}초 이상 간격 필요"
                )
            s["last_action_at"] = now

    def holds(self, op: str) -> bool:
        """op 가 지금 MCP 에 점유돼 있는가(TTL 안). 로더 폴링을 빠르게 유지하는 근거."""
        with self._lock:
            s = self._active.get(op)
            return s is not None and time.monotonic() - s["connected_at"] <= mcp_policy.MCP_OP_TTL_S

    def disconnect(self, op: str) -> None:
        with self._lock:
            _ = self._active.pop(op, None)


_HOLDER = _Holder()


def mcp_holds(op: str) -> bool:
    """MCP 에이전트가 이 op 를 점유 중이면 True — 관리 화면이 열린 것과 같게 취급한다.

    에이전트는 관리 화면처럼 `/agent/session` 을 주기적으로 부르지 않는다. 이걸 안 보면
    connect 10초 뒤 로더가 idle(20초 간격 폴링)로 떨어져 액션이 최대 20초 늦게 실행된다.
    """
    return _HOLDER.holds(op)


async def list_recipes(site_id: str | None = None, *, repo: Any) -> List[Dict[str, Any]]:
    """사람이 저장한 레시피 목록. site_id 를 주면 그 사이트만, 생략하면 전부(각 행에 host 포함)."""
    return await repo.list_recipes(site_id)


async def run_recipe(op: str, recipe_id: str, *, repo: Any) -> Dict[str, Any]:
    """저장된 레시피를 실행하고 해당 단계를 세션 큐에 발행합니다."""
    recipe = await repo.get_recipe(recipe_id)
    if recipe is None:
        raise MCPPolicyError("recipe 없음")
    
    # allowlist 강제 (게이트 검사 지점)
    host = recipe.get("host")
    if not _host_ok(host):
        raise MCPPolicyError(f"host 비허용: {host}")

    # 레시피는 탐색 단계(steps)와 마지막 추출(extract)을 따로 저장한다(UI saveRecipe·불러오기와 같은 규칙).
    # 추출을 빼고 실행하면 오류 없이 아무것도 수집하지 않으므로, UI 불러오기처럼 끝에 붙인다.
    steps = list(recipe.get("steps") or [])
    if recipe.get("extract"):
        steps.append(recipe["extract"])
    # 발행 시점 화이트리스트 재검증(defense-in-depth) — 저장 검증 단일 방어선에만
    # 의존하지 않는다. script 등 비-화이트리스트 step이 다른 경로로 DB에 들어와도 차단.
    if len(steps) > mcp_policy.MCP_MAX_SEQUENCE_LEN:
        raise MCPPolicyError(f"step 상한 초과({len(steps)}>{mcp_policy.MCP_MAX_SEQUENCE_LEN})")
    try:
        validated = parse_steps(steps)   # UI 전체 재생과 같은 검증(전부 통과해야 발행)
    except StepsError as e:
        raise MCPPolicyError(f"비허용 step: {e}")
    ref_url = await repo.last_client_url(op)
    for v in validated:
        bad = frame_origin_violation(v, ref_url)
        if bad:
            raise MCPPolicyError(f"frame cross-origin 차단: {bad}")
    # 전 step 검증 통과 후에만 발행(원자성 — 중간 실패 시 부분 발행 금지).
    for v in validated:
        SESSIONS.enqueue(op, {"cmd": "action", "spec": v.model_dump()})

    return {"enqueued": len(validated), "op": op}


async def get_result(op: str) -> Dict[str, Any]:
    """지정된 작업(op)에 대한 세션의 최신 상태 및 결과를 반환합니다."""
    return SESSIONS.status(op)


async def connect(op: str, host: str | None = None, *, repo: Any = None) -> Dict[str, Any]:
    """MCP 점유 세션을 연결하고 관리자 권한을 표시합니다.

    host를 명시하면 그 값으로 allowlist를 검증한다(가드 누적). host를 생략하고
    repo가 주어지면 해당 op의 최근 client_meta.url에서 hostname을 자동 유도해
    바인딩한다(op→host 자동 강제 — 호출자가 host를 깜빡해도 무방비가 되지 않도록).
    repo도 없고 host도 없으면 미바인딩(하위호환, S1 기본 계약만 적용).
    """
    resolved_host = host
    if resolved_host is None and repo is not None:
        last_url = await repo.last_client_url(op)
        if last_url:
            resolved_host = urlparse(last_url).hostname
    if resolved_host is not None and not _host_ok(resolved_host):
        # 첫 action 까지 기다리지 않고 connect 에서 바로 알린다(무엇을 고치면 되는지 포함).
        raise MCPPolicyError(
            f"host 비허용: {resolved_host} — 서버 설정 MCP_HOST_ALLOWLIST 에 이 호스트를 추가해야 제어할 수 있다"
        )
    _HOLDER.connect(op, resolved_host)
    SESSIONS.mark_admin(op)
    return SESSIONS.status(op)


ACTION_WAIT_DEFAULT_S = 10.0
ACTION_WAIT_MAX_S = 30.0
_WAIT_STEP_S = 0.2


async def await_action_result(
    registry: Any, op: str, seq: int, action_name: str, timeout_s: float, step_s: float = _WAIT_STEP_S,
) -> Dict[str, Any] | None:
    """seq 뒤에 들어온, 이름이 action_name 인 결과를 timeout_s 안에 기다린다. 없으면 None.

    다른 액션의 결과(예: 앞서 보낸 click 의 늦은 회신)는 건너뛰고 계속 기다린다.
    registry 는 SessionRegistry(테스트는 새 인스턴스를 넣는다).
    """
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        await asyncio.sleep(step_s)
        _, res = registry.result_since(op, seq)
        if res is not None and res.get("action") == action_name:
            return dict(res)
    return None


async def action(
    op: str, spec: Dict[str, Any], wait_s: float = ACTION_WAIT_DEFAULT_S, *, repo: Any = None
) -> Dict[str, Any]:
    """화이트리스트 검증을 통과한 단발 액션을 큐에 넣고, 탭이 회신할 때까지 기다려 결과를 돌려줍니다.

    전에는 enqueued 만 돌려줘 에이전트가 get_result 를 반복 조회하며 "어느 액션의 결과인지"
    짐작해야 했다. 결과 회신 순번(result_seq)이 넘어가고 같은 종류의 액션 결과가 오면 완료로 본다.
    wait_s<=0 이면 예전처럼 큐에만 넣는다.
    """
    try:
        validated = parse_action(spec)
    except Exception as e:
        raise MCPPolicyError(f"비허용 액션: {e}")
    if repo is not None:   # HTTP /agent/action 과 같은 서버측 frame same-origin 방어
        bad = frame_origin_violation(validated, await repo.last_client_url(op))
        if bad:
            raise MCPPolicyError(f"frame cross-origin 차단: {bad}")
    _HOLDER.gate_action(op)
    seq, _ = SESSIONS.result_since(op, 0)
    # 정규화된 모델을 발행(원본 spec의 extra 필드 밀반입 방지 — HTTP 경로와 일관).
    SESSIONS.enqueue(op, {"cmd": "action", "spec": validated.model_dump()})
    if wait_s <= 0:
        return {"op": op, "action": validated.action, "enqueued": 1}
    res = await await_action_result(SESSIONS, op, seq, validated.action, min(wait_s, ACTION_WAIT_MAX_S))
    if res is not None:
        return {"op": op, "action": validated.action, "done": True, "result": res.get("verify")}
    st = SESSIONS.status(op)
    return {
        "op": op, "action": validated.action, "done": False, "connected": st["connected"],
        "hint": "탭이 제때 회신하지 않았다 — get_result 로 다시 보거나, connected=false 면 탭에서 북마크릿을 다시 눌러야 한다.",
    }


async def list_sessions() -> List[Dict[str, Any]]:
    """지금 연결된(최근 30초 안에 폴링한) 탭 목록 — op·탭 주소·MCP 점유 여부."""
    rows = SESSIONS.connected_sessions()
    for r in rows:
        r["held_by_mcp"] = _HOLDER.holds(r["op"])
    return rows


async def disconnect(op: str) -> Dict[str, Any]:
    """세션을 해제합니다."""
    _HOLDER.disconnect(op)
    return {"op": op, "disconnected": True}

