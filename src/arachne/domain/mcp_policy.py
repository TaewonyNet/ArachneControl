# -*- coding: utf-8 -*-
"""MCP 정책 정의 모듈.

S0~S2 정책 상수 및 host allowlist 검증 함수를 제공합니다.
"""
MCP_HOST_ALLOWLIST: frozenset[str] = frozenset()  # 코드 고정 목록(기본 비어 있음 — 테스트가 교체)
# 운영 허용 목록의 기본값(설정 `MCP_HOST_ALLOWLIST`). 내 컴퓨터 주소만 — 공개 사이트는 사용자가 적어야 열린다.
# 빈 문자열로 설정하면 전부 거부.
DEFAULT_HOSTS: str = "localhost,127.0.0.1,::1"
MCP_MAX_CONCURRENT: int = 3
MCP_ACTION_MIN_INTERVAL_S: float = 1.5
MCP_OP_TTL_S: int = 900
MCP_ALLOW_RECIPE_SAVE: bool = False
MCP_MAX_SEQUENCE_LEN: int = 20

def parse_hosts(raw: str | None) -> frozenset[str]:
    """`"a.com, localhost"` → {"a.com", "localhost"} (소문자, 공백·빈 항목 제거)."""
    return frozenset(h.strip().lower() for h in (raw or "").split(",") if h.strip())


def host_allowed(host: str | None, configured: frozenset[str] = frozenset()) -> bool:
    """host 가 코드 고정 목록(MCP_HOST_ALLOWLIST, 런타임 참조 — 테스트 monkeypatch 가능) 또는
    설정 목록(configured)에 있으면 True. host 가 없으면 거부."""
    import arachne.domain.mcp_policy as p
    if not host:
        return False
    h = host.lower()
    return h in p.MCP_HOST_ALLOWLIST or h in configured
