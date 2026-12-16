"""설치본 스모크 — `arachne serve`를 띄워 WebUI·MCP 인증이 실제로 동작하는지 본다.

    python scripts/install_smoke.py [--port 8123] [--arachne <실행 파일 경로>]

설치기(install/arachne_setup.py setup)가 끝난 뒤 CI install 잡(윈도·맥·리눅스)이 부른다.
표준 라이브러리만 쓴다. 토큰은 ~/.arachne/env(ARACHNE_HOME)에서 읽고 출력하지 않는다.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

_INIT = {
    "jsonrpc": "2.0", "id": 1, "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
               "clientInfo": {"name": "install-smoke", "version": "0"}},
}


def _token() -> str:
    home = Path(os.environ.get("ARACHNE_HOME") or Path.home() / ".arachne")
    for line in (home / "env").read_text(encoding="utf-8").splitlines():
        if line.startswith("ADMIN_TOKEN="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("설정 파일에 ADMIN_TOKEN 없음")


def _post_mcp(base: str, token: str | None) -> int:
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(base + "/mcp/", data=json.dumps(_INIT).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return int(r.status)
    except urllib.error.HTTPError as e:
        return int(e.code)


def main() -> int:
    if os.name == "nt":  # 결과 줄의 한글이 cp1252 출력에서 죽지 않게(arachne CLI·설치기와 같은 처리)
        for stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure:
                reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8123)
    ap.add_argument("--arachne", default=shutil.which("arachne") or "arachne")
    args = ap.parse_args()
    base = f"http://127.0.0.1:{args.port}"
    proc = subprocess.Popen([args.arachne, "serve", "--port", str(args.port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(base + "/health", timeout=1)
                break
            except (urllib.error.URLError, OSError):
                time.sleep(0.5)
        else:
            raise SystemExit("서버가 뜨지 않음")
        status = json.load(urllib.request.urlopen(base + "/status", timeout=5))
        checks = {
            "version 노출": status.get("version") not in (None, "unknown"),
            "MCP 무토큰 401": _post_mcp(base, None) == 401,
            "MCP 토큰 200": _post_mcp(base, _token()) == 200,
        }
        for name, ok in checks.items():
            print(f"  {'OK' if ok else 'XX'} {name}")
        return 0 if all(checks.values()) else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
