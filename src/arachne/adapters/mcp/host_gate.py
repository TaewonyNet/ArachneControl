"""MCP DNS-rebinding 방어 — 순수 함수(앱·설정 없이 단위 테스트).

SDK 의 정적 allowed_hosts 대신 요청마다 "지금 이 서버의 주소"로 Host/Origin 을 본다. 터널 주소는
기동 뒤에야 정해지므로 정적 목록으로는 https 로 연 MCP 가 421 로 막혔다(v1.4 수정).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from urllib.parse import urlparse

LOCAL_HOSTNAMES = frozenset({"127.0.0.1", "localhost", "::1"})


def allowed_hostnames(urls: Iterable[str | None]) -> set[str]:
    """localhost + 주어진 주소(PUBLIC_URL, 현재 터널 주소 등)들의 호스트명. 빈 값은 건너뛴다."""
    names = set(LOCAL_HOSTNAMES)
    for url in urls:
        if url:
            host = urlparse(url).hostname
            if host:
                names.add(host.lower())
    return names


def host_allowed(headers: Mapping[str, str], allowed: set[str]) -> bool:
    """Host 가 허용 목록에 있어야 하고, Origin 이 있으면 그것도 있어야 한다. 헤더 키는 소문자."""
    host = (urlparse("//" + headers.get("host", "")).hostname or "").lower()
    if host not in allowed:
        return False
    origin = headers.get("origin")
    if origin:
        return (urlparse(origin).hostname or "").lower() in allowed
    return True
