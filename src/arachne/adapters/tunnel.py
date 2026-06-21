"""Cloudflare try-tunnel 관리자 — specs/21_tunnel.md §3.

lifespan 내에서만 생성·종료. shell=False 강제(인젝션 방지).
"""
from __future__ import annotations

import asyncio
import logging
import re
import shutil
import signal
from typing import Any

logger = logging.getLogger("arachne.tunnel")

_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def parse_tunnel_url(text: str) -> str | None:
    """cloudflared 출력 텍스트에서 trycloudflare.com URL 추출."""
    m = _URL_RE.search(text)
    return m.group(0) if m else None


class TunnelManager:
    """cloudflared try-tunnel 수명 관리 (specs/21 §3)."""

    def __init__(self) -> None:
        self._proc: asyncio.subprocess.Process | None = None

    async def start_background(
        self,
        state: Any,          # app.state — base_url·tunnel_mode 직접 업데이트
        port: int,
        wait_secs: int,
    ) -> None:
        """백그라운드 태스크용 — 반환값 없음."""
        if shutil.which("cloudflared") is None:
            state.tunnel_mode = "missing"
            logger.warning("cloudflared 미발견 — 로컬 전용(tunnel_mode=missing). PUBLIC_URL 또는 cloudflared 필요.")
            return

        try:
            self._proc = await asyncio.create_subprocess_exec(
                "cloudflared", "tunnel", "--url", f"http://localhost:{port}", "--no-autoupdate",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                shell=False,
            )
        except Exception as e:
            state.tunnel_mode = "missing"
            logger.warning("cloudflared 시작 실패: %s", e)
            return

        # URL 탐지 루프 실행
        assert self._proc is not None and self._proc.stdout is not None
        try:
            url = await asyncio.wait_for(self._read_url_from_stream(), timeout=wait_secs)
            if url:
                state.base_url = url
                state.tunnel_mode = "connected"
                logger.info("🌐 공개 URL: %s", url)
                logger.info("WebUI: %s/ui", url)
            else:
                state.tunnel_mode = "timeout"
                # 스트림 EOF = 프로세스 조기 종료 가능성 → returncode 확정 후 비정상 종료 로깅
                # (specs/21 §3-5: returncode≠0,≠-SIGTERM이면 WARN). 좀비 방지 reap 겸함.
                rc = self._proc.returncode if self._proc else None
                if rc is None and self._proc is not None:
                    try:
                        rc = await asyncio.wait_for(self._proc.wait(), timeout=1.0)
                    except Exception:
                        rc = None
                if isinstance(rc, int) and rc not in (0, -signal.SIGTERM):
                    logger.warning("cloudflared 비정상 종료(returncode=%s) — URL 미발견, 로컬 전용.", rc)
                else:
                    logger.warning("cloudflared 출력 스트림 종료됨 — URL 발견 실패.")
        except asyncio.TimeoutError:
            state.tunnel_mode = "timeout"
            logger.warning("cloudflared URL 탐지 타임아웃(%ds) — 로컬 전용으로 계속.", wait_secs)
        except Exception as e:
            state.tunnel_mode = "timeout"
            logger.warning("cloudflared 출력 읽기 실패: %s", e)

    async def _read_url_from_stream(self) -> str | None:
        assert self._proc is not None and self._proc.stdout is not None
        while True:
            line_bytes = await self._proc.stdout.readline()
            if not line_bytes:
                return None
            line = line_bytes.decode("utf-8", errors="replace")
            url = parse_tunnel_url(line)
            if url:
                return url

    async def stop(self) -> None:
        """터널 서브프로세스 정리 (SIGTERM → 3s → SIGKILL)."""
        if self._proc is None:
            return
        try:
            self._proc.send_signal(signal.SIGTERM)
            try:
                # wait_for timeout은 Python 3.10에서 지원됨
                await asyncio.wait_for(self._proc.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                self._proc.kill()
                await self._proc.wait()
        except ProcessLookupError:
            pass
        finally:
            self._proc = None
