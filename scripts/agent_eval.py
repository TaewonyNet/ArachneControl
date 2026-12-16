"""실제 에이전트로 MCP 를 검증한다 — 사람이 화면을 눌러 확인하던 것을 대신한다.

하는 일:
  1. 헤드리스 크롬으로 서버의 튜토리얼 샘플 상점을 열고 로더를 넣는다(북마크릿 클릭과 같음).
  2. `claude -p` 를 arachne MCP 도구만 쓰게 띄워 과제를 준다. op 는 알려 주지 않는다
     — 에이전트가 list_sessions 로 스스로 찾아야 한다.
  3. 답에 상품 이름 10개(더보기 뒤에 숨은 5개 포함)가 모두 있으면 통과. 턴·비용·도구 호출·
     오류 수를 출력한다.

모델을 부르므로 비용이 든다(1회 약 0.2달러, sonnet) — CI 가 아니라 손으로 돌린다.
결정적인 같은 흐름은 tests/e2e/test_e2e_mcp_server.py (GT-mcp-server) 가 모델 없이 지킨다.

    uv run arachne serve                           # 다른 터미널(ENABLE_MCP=1)
    uv run python scripts/agent_eval.py            # 토큰은 ARACHNE_TOKEN 또는 ~/.arachne/env
    uv run python scripts/agent_eval.py --server https://<공개주소> --runs 3

토큰은 화면에 찍지 않고, MCP 설정 파일은 0600 임시 파일로 만들었다가 지운다.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

EXPECTED = [
    "거미줄 노트 A5", "실크 젤펜 0.38", "육각 연필 12본", "투명 자 30cm", "마스킹테이프 세트",
    "크라프트 봉투 10매", "미니 스테이플러", "형광펜 5색", "포스트잇 대용량", "가죽 필통",
]
PROMPT = (
    "사용자가 브라우저에서 샘플 상점 페이지를 열고 Arachne 북마크릿으로 연결해 두었다. "
    "arachne MCP 도구만 써서 이 상점의 상품 이름을 전부(처음엔 일부만 보이고 버튼을 눌러야 "
    "나머지가 나옴) 가져와 번호 목록으로 답하라. 끝나면 세션을 반납하라. "
    "막히면 무엇이 부족했는지 정확히 적어라."
)


def read_token() -> str:
    tok = os.environ.get("ARACHNE_TOKEN", "").strip()
    if tok:
        return tok
    home = Path(os.environ.get("ARACHNE_HOME", Path.home() / ".arachne"))
    env = home / "env"
    if env.is_file():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("ADMIN_TOKEN="):
                return line.split("=", 1)[1].strip()
    sys.exit("관리 토큰이 없습니다 — ARACHNE_TOKEN 을 주거나 ~/.arachne/env 를 만드세요(arachne setup).")


def create_op(server: str, token: str) -> str:
    req = urllib.request.Request(
        f"{server}/agent/operators",
        data=json.dumps({"label": "agent-eval"}).encode(),
        headers={"Content-Type": "application/json", "X-Admin-Token": token},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return str(json.load(r)["op_id"])


def summarize(stream: str) -> dict[str, Any]:
    """claude -p stream-json → 호출 목록·오류 수·최종 답·턴·비용."""
    calls: list[str] = []
    errors = 0
    final: dict[str, Any] = {}
    for line in stream.splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("type") == "assistant":
            for c in m["message"]["content"]:
                if c.get("type") == "tool_use" and c["name"].startswith("mcp__arachne__"):
                    spec = (c.get("input") or {}).get("spec") or {}
                    calls.append(c["name"].split("__")[-1] + (f":{spec.get('action')}" if spec else ""))
        elif m.get("type") == "user":
            for c in m["message"]["content"]:
                if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("is_error"):
                    errors += 1
        elif m.get("type") == "result":
            final = m
    return {
        "calls": calls, "errors": errors, "answer": final.get("result", ""),
        "turns": final.get("num_turns"), "cost_usd": final.get("total_cost_usd"),
    }


def grade(answer: str) -> list[str]:
    """답에서 빠진 상품 이름 목록. 비면 통과."""
    return [n for n in EXPECTED if n not in answer]


def run_once(server: str, token: str, model: str, timeout_s: int, keep: str | None = None) -> dict[str, Any]:
    from playwright.sync_api import sync_playwright

    op = create_op(server, token)
    with tempfile.TemporaryDirectory(prefix="arachne-eval-") as tmp:
        cfg = Path(tmp) / "mcp.json"
        fd = os.open(cfg, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"mcpServers": {"arachne": {
                "type": "http", "url": f"{server}/mcp/",
                "headers": {"Authorization": f"Bearer {token}"},
            }}}, f)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"{server}/tutorial/shop.html", wait_until="load")
            page.add_script_tag(url=f"{server}/agent/loader.v2.js?op={op}")
            page.wait_for_timeout(2500)  # 첫 폴링으로 탭 주소 등록
            t0 = time.monotonic()
            # 출력은 파일로 받는다(PIPE 는 버퍼가 차면 claude 가 멈춘다).
            out_path = Path(tmp) / "out.jsonl"
            err_path = Path(tmp) / "err.txt"
            with open(out_path, "w", encoding="utf-8") as fo, open(err_path, "w", encoding="utf-8") as fe:
                proc = subprocess.Popen(
                    ["claude", "-p", PROMPT, "--model", model, "--mcp-config", str(cfg),
                     "--strict-mcp-config", "--allowedTools", "mcp__arachne__*",
                     "--max-turns", "30", "--output-format", "stream-json", "--verbose"],
                    cwd=tmp, stdout=fo, stderr=fe, text=True,
                )
                # 에이전트가 도는 동안 페이지(로더)가 계속 폴링하도록 이 스레드의 브라우저 루프를 돌린다.
                while proc.poll() is None and time.monotonic() - t0 < timeout_s:
                    page.wait_for_timeout(500)
                if proc.poll() is None:
                    proc.kill()
            out = out_path.read_text(encoding="utf-8")
            err = err_path.read_text(encoding="utf-8")
            if keep:
                shutil.copy(out_path, Path(keep) / f"agent_eval_{op}.jsonl")
            products = page.evaluate("document.querySelectorAll('.product').length")
            browser.close()
    res = summarize(out)
    res["seconds"] = round(time.monotonic() - t0, 1)
    res["stderr"] = err[-400:]
    res["products_on_page"] = products
    res["missing"] = grade(res["answer"])
    res["passed"] = not res["missing"]
    return res


def main() -> None:
    ap = argparse.ArgumentParser(description="실제 에이전트(claude -p)로 Arachne MCP 를 검증")
    ap.add_argument("--server", default="http://127.0.0.1:8000", help="Arachne 서버 주소")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--timeout", type=int, default=420, help="1회 제한 시간(초)")
    ap.add_argument("--keep", help="에이전트 대화 기록(stream-json)을 남길 디렉터리")
    args = ap.parse_args()
    if not shutil.which("claude"):
        sys.exit("claude CLI 가 필요합니다(Claude Code).")
    server = args.server.rstrip("/")
    token = read_token()

    passed = 0
    for i in range(1, args.runs + 1):
        r = run_once(server, token, args.model, args.timeout, args.keep)
        passed += r["passed"]
        status = "통과" if r["passed"] else "실패"
        print(f"[{i}/{args.runs}] {status} · 턴 {r['turns']} · ${r['cost_usd']} · {r['seconds']}s · "
              f"도구 오류 {r['errors']} · 페이지 상품 {r['products_on_page']}")
        print("   호출: " + " → ".join(r["calls"]))
        if r["missing"]:
            print("   빠진 상품: " + ", ".join(r["missing"]))
            print("   에이전트 답(앞부분): " + r["answer"][:600].replace("\n", " "))
            if not r["answer"] and r["stderr"]:
                print("   claude stderr: " + r["stderr"].replace("\n", " "))
    print(f"결과: {passed}/{args.runs} 통과")
    sys.exit(0 if passed == args.runs else 1)


if __name__ == "__main__":
    main()
