# -*- coding: utf-8 -*-
"""MCP 도구 인터페이스 구현.

S0 스펙에 맞추어 저장된 레시피를 조회하고 실행하며 결과를 조회하는 도구를 제공합니다.
"""
import threading
import time
from typing import Any, List, Dict
from urllib.parse import urlparse

from arachne.domain import mcp_policy
from arachne.domain.mcp_policy import host_allowed
from arachne.domain.actions import parse_action
from arachne.adapters.session_registry import SESSIONS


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
            self._active[op] = {"connected_at": time.monotonic(), "last_action_at": 0.0, "host": host}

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
            if host is not None and not host_allowed(host):
                raise MCPPolicyError(f"host 비허용: {host}")
            if now - s["last_action_at"] < mcp_policy.MCP_ACTION_MIN_INTERVAL_S:  # ← rate
                raise MCPPolicyError("rate-limit: 액션 간격 미달")
            s["last_action_at"] = now

    def disconnect(self, op: str) -> None:
        with self._lock:
            _ = self._active.pop(op, None)


_HOLDER = _Holder()


async def list_recipes(site_id: str, *, repo: Any) -> List[Dict[str, Any]]:
    """지정된 사이트 ID에 귀속된 사람이 작성한 레시피 목록을 반환합니다."""
    return await repo.list_recipes(site_id)


async def run_recipe(op: str, recipe_id: str, *, repo: Any) -> Dict[str, Any]:
    """저장된 레시피를 실행하고 해당 단계를 세션 큐에 발행합니다."""
    recipe = await repo.get_recipe(recipe_id)
    if recipe is None:
        raise MCPPolicyError("recipe 없음")
    
    # allowlist 강제 (게이트 검사 지점)
    host = recipe.get("host")
    if not host_allowed(host):
        raise MCPPolicyError(f"host 비허용: {host}")

    steps = recipe.get("steps", [])
    # 발행 시점 화이트리스트 재검증(defense-in-depth) — 저장 검증 단일 방어선에만
    # 의존하지 않는다. script 등 비-화이트리스트 step이 다른 경로로 DB에 들어와도 차단.
    if len(steps) > mcp_policy.MCP_MAX_SEQUENCE_LEN:
        raise MCPPolicyError(f"step 상한 초과({len(steps)}>{mcp_policy.MCP_MAX_SEQUENCE_LEN})")
    validated = []
    for step in steps:
        try:
            validated.append(parse_action(step))   # script/eval 류는 ValidationError
        except Exception as e:
            raise MCPPolicyError(f"비허용 step: {e}")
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
    _HOLDER.connect(op, resolved_host)
    SESSIONS.mark_admin(op)
    return SESSIONS.status(op)


async def action(op: str, spec: Dict[str, Any]) -> Dict[str, Any]:
    """화이트리스트 검증을 통과한 단발 액션을 큐에 발행합니다."""
    try:
        validated = parse_action(spec)
    except Exception as e:
        raise MCPPolicyError(f"비허용 액션: {e}")
    _HOLDER.gate_action(op)
    # 정규화된 모델을 발행(원본 spec의 extra 필드 밀반입 방지 — HTTP 경로와 일관).
    SESSIONS.enqueue(op, {"cmd": "action", "spec": validated.model_dump()})
    return {"op": op, "enqueued": 1}


async def disconnect(op: str) -> Dict[str, Any]:
    """세션을 해제합니다."""
    _HOLDER.disconnect(op)
    return {"op": op, "disconnected": True}

