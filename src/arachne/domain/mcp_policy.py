# -*- coding: utf-8 -*-
"""MCP 정책 정의 모듈.

S0~S2 정책 상수 및 host allowlist 검증 함수를 제공합니다.
"""
MCP_HOST_ALLOWLIST: frozenset[str] = frozenset()  # 기본 거부(opt-in)
MCP_MAX_CONCURRENT: int = 3
MCP_ACTION_MIN_INTERVAL_S: float = 1.5
MCP_OP_TTL_S: int = 900
MCP_ALLOW_RECIPE_SAVE: bool = False
MCP_MAX_SEQUENCE_LEN: int = 20

def host_allowed(host: str | None) -> bool:
    """모듈 속성 MCP_HOST_ALLOWLIST를 런타임 참조(테스트 monkeypatch 가능)."""
    import arachne.domain.mcp_policy as p
    return bool(host) and host in p.MCP_HOST_ALLOWLIST
