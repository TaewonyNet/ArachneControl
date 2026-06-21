#!/usr/bin/env python3
"""cloudflared quick tunnel 헬퍼 — 공개 https URL로 서버 노출(실 공개사이트 주입용).

공개 사이트(https)는 localhost 리소스 로드를 Private Network Access로 차단하므로,
실 네이트 등 자동화 테스트는 공개 URL이 필요하다. cloudflared 무계정 quick tunnel 사용.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import time

_URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def parse_tunnel_url(text: str) -> str | None:
    """cloudflared 로그 라인에서 공개 트런넬 URL을 추출(없으면 None)."""
    m = _URL_RE.search(text)
    return m.group(0) if m else None


def open_quick_tunnel(local_port: int, timeout: float = 40.0) -> tuple[subprocess.Popen[str], str]:
    """`cloudflared tunnel --url http://localhost:<port>` 기동 → (proc, 공개URL) 반환.

    cloudflared 미설치 시 FileNotFoundError. timeout 내 URL 미파싱 시 RuntimeError.
    호출자는 proc.terminate()로 정리해야 한다.
    """
    if shutil.which("cloudflared") is None:
        raise FileNotFoundError("cloudflared 미설치")
    proc = subprocess.Popen(
        ["cloudflared", "tunnel", "--url", f"http://localhost:{local_port}"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    deadline = time.time() + timeout
    assert proc.stdout is not None
    while time.time() < deadline:
        line = proc.stdout.readline()
        if line:
            url = parse_tunnel_url(line)
            if url:
                return proc, url
        elif proc.poll() is not None:
            break
    proc.terminate()
    raise RuntimeError("cloudflared 터널 URL 파싱 실패(시간 초과)")
