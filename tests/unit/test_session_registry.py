"""SessionRegistry 만료 단위테스트 — GT-hardening (인메모리 무한증가 방지)."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from arachne.adapters.session_registry import (  # noqa: E402
    SESSION_TTL_SECONDS,
    SessionRegistry,
)


def test_evict_stale_removes_idle_sessions_GT_hardening():
    """GT-hardening: TTL 초과 세션은 제거, 최근 세션은 유지(메모리 누수 방지)."""
    reg = SessionRegistry()
    reg.drain("op_old")   # last_poll=now
    reg.drain("op_new")   # last_poll=now
    # op_old을 TTL 초과로 강제
    reg._sessions["op_old"].last_poll = (
        datetime.now(timezone.utc) - timedelta(seconds=SESSION_TTL_SECONDS + 10)
    )
    removed = reg.evict_stale()
    assert removed == 1
    assert "op_old" not in reg._sessions
    assert "op_new" in reg._sessions
