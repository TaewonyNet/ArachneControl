"""인메모리 라이브 제어 세션 레지스트리 (specs/17).

북마크릿(op)별 명령 큐 + 최신 결과 + 연결 상태를 메모리에 보관한다.
교정(라이브 제어)은 휘발성 상태이므로 DB가 아닌 프로세스 메모리에 둔다.
(저장된 규칙·교정 히스토리는 DB. 여기는 '지금 연결됨/대기 명령/방금 결과'만.)
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from typing import Any

# 연결 판정 임계 — 느린 하트비트(8s) + 탭 전환 지연을 흡수하도록 넉넉히.
CONNECTED_WINDOW_SECONDS = 20.0
# 어드민 비활성 판정 — 이 시간 넘게 교정창을 안 보면 로더에 '느려져'(idle) 신호.
# (관리자 탭이 백그라운드로 가면 브라우저가 폴링을 스로틀하므로 여유를 둔다)
ADMIN_IDLE_SECONDS = 10.0
# 세션 만료 — 마지막 활동이 이보다 오래된 세션은 제거(인메모리 무한 증가 방지).
SESSION_TTL_SECONDS = 1800.0


class _Session:
    __slots__ = ("last_poll", "pending", "last_result", "last_result_at", "last_admin", "last_extract")

    def __init__(self) -> None:
        self.last_poll: datetime | None = None
        self.pending: list[dict[str, Any]] = []
        self.last_result: dict[str, Any] | None = None
        self.last_result_at: datetime | None = None
        self.last_admin: datetime | None = None  # 어드민 교정창 활성 표시
        self.last_extract: dict[str, Any] | None = None  # 추출 결과는 별도 보존(검증에 안 덮임)


class SessionRegistry:
    """op별 라이브 세션 상태(스레드 안전)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, _Session] = {}
        self._last_evict = datetime.now(timezone.utc)

    def _get(self, op: str) -> _Session:
        s = self._sessions.get(op)
        if s is None:
            s = _Session()
            self._sessions[op] = s
        return s

    def evict_stale(self, now: datetime | None = None) -> int:
        """마지막 활동(poll/admin/result)이 TTL 초과한 세션 제거. 제거 수 반환."""
        now = now or datetime.now(timezone.utc)
        removed = 0
        for op in list(self._sessions.keys()):
            s = self._sessions[op]
            last = max((t for t in (s.last_poll, s.last_admin, s.last_result_at) if t),
                       default=None)
            if last is None or (now - last).total_seconds() > SESSION_TTL_SECONDS:
                del self._sessions[op]
                removed += 1
        return removed

    def _maybe_evict(self) -> None:
        """드레인 시 가끔(60s 간격) 만료 청소 — O(n^2) 방지."""
        now = datetime.now(timezone.utc)
        if (now - self._last_evict).total_seconds() >= 60.0:
            self._last_evict = now
            self.evict_stale(now)

    def enqueue(self, op: str, command: dict[str, Any]) -> None:
        """UI가 trial 명령을 세션 큐에 적재."""
        with self._lock:
            self._get(op).pending.append(command)

    def drain(self, op: str) -> list[dict[str, Any]]:
        """loader 폴링: 대기 명령을 반환하고 비운다. last_poll 갱신(연결 표시)."""
        with self._lock:
            self._maybe_evict()
            s = self._get(op)
            s.last_poll = datetime.now(timezone.utc)
            cmds = s.pending
            s.pending = []
            return cmds

    def set_result(self, op: str, result: dict[str, Any]) -> None:
        """loader가 trial/클릭-픽 결과 회신."""
        with self._lock:
            s = self._get(op)
            s.last_result = result
            s.last_result_at = datetime.now(timezone.utc)
            # 추출(목록) 결과는 별도 보존 — 뒤따르는 다른 액션 검증에 덮이지 않게.
            if result.get("action") == "extract":
                s.last_extract = result

    def mark_admin(self, op: str) -> None:
        """어드민 교정창이 세션을 보고 있음(활성). poll이 이 동안만 지속."""
        with self._lock:
            self._get(op).last_admin = datetime.now(timezone.utc)

    def admin_active(self, op: str) -> bool:
        """어드민이 최근(ADMIN_IDLE 내) 교정창을 보고 있는가."""
        with self._lock:
            s = self._sessions.get(op)
            if s is None or s.last_admin is None:
                return False
            return (datetime.now(timezone.utc) - s.last_admin).total_seconds() <= ADMIN_IDLE_SECONDS

    def admin_left(self, op: str) -> bool:
        """어드민이 활성이었다가 떠났는가 → loader는 느린 하트비트로 전환(죽지 않음).

        한 번도 안 연 경우(last_admin None)는 idle 아님(초기 연결·교정 대기 허용).
        """
        with self._lock:
            s = self._sessions.get(op)
            if s is None or s.last_admin is None:
                return False
            return (datetime.now(timezone.utc) - s.last_admin).total_seconds() > ADMIN_IDLE_SECONDS

    def status(self, op: str) -> dict[str, Any]:
        """UI 폴링: 연결 여부 + 최신 결과."""
        with self._lock:
            # 어드민 폴링 경로에서도 만료 청소 — loader drain이 끊겨도(모든 loader 이탈)
            # 어드민이 폴링하는 한 evict가 계속 돌아 인메모리 세션 누수를 막는다.
            self._maybe_evict()
            s = self._sessions.get(op)
            if s is None:
                return {"op": op, "connected": False, "last_poll": None,
                        "last_result": None, "last_result_at": None, "last_extract": None}
            connected = False
            if s.last_poll is not None:
                age = (datetime.now(timezone.utc) - s.last_poll).total_seconds()
                connected = age <= CONNECTED_WINDOW_SECONDS
            return {
                "op": op,
                "connected": connected,
                "last_poll": s.last_poll.isoformat() if s.last_poll else None,
                "last_result": s.last_result,
                "last_result_at": s.last_result_at.isoformat() if s.last_result_at else None,
                "last_extract": s.last_extract,
            }


# 앱 전역 단일 레지스트리
SESSIONS = SessionRegistry()
