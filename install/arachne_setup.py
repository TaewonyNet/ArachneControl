#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Arachne 설치기 — 프로그램 설치 + MCP 등록을 한 명령으로.

uv 가 있으면 (윈도·맥·리눅스 같은 명령):

    uv run https://raw.githubusercontent.com/TaewonyNet/ArachneControl/main/install/arachne_setup.py setup

uv 가 없으면 `install/setup.sh`(맥·리눅스) · `install/setup.ps1`(윈도)이 uv 를 깔고 위 명령을 부른다.

명령
    setup      프로그램 설치(uv tool) → 사용자 설정(~/.arachne/env, 관리 토큰) → Claude Code 에 MCP 등록
    mcp        프로그램 설치 없이, 이미 떠 있는 Arachne 서버(--server)를 MCP 로만 등록
    status     설치·설정·서버·MCP 등록 상태 점검
    uninstall  프로그램·MCP 등록 제거(--purge 면 ~/.arachne 데이터도 삭제)

보안 원칙
    - 토큰 값은 화면에 출력하지 않는다. 설정 파일은 소유자만 읽기(0600, 디렉터리 0700).
    - 원격 서버 토큰은 화면 입력(getpass) 또는 ARACHNE_TOKEN 환경 변수로만 받는다(인자로 받지 않음 — 셸 기록에 남음).
    - 표준 라이브러리만 사용(추가 패키지 다운로드 없음). 프로그램 설치 원본은 --ref 로 고정할 수 있다.

시험용 환경 변수: ARACHNE_HOME(설정 위치) · ARACHNE_SOURCE(설치 원본 경로/URL).
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import secrets
import shutil
import stat
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

REPO = "https://github.com/TaewonyNet/ArachneControl"
DEFAULT_REF = "v1.4.1"   # 릴리스 태그에 고정(검증된 버전). 최신 개발본은 --ref main
PACKAGE = "arachne"
MCP_NAME = "arachne"
DEFAULT_PORT = 8000
TOOL_PYTHON = "3.12"


# ── 출력 ────────────────────────────────────────────────────────────────────

def say(msg: str) -> None:
    print(msg, flush=True)


def warn(msg: str) -> None:
    print(f"[주의] {msg}", file=sys.stderr, flush=True)


class SetupError(Exception):
    """설치를 멈춰야 하는 사유(사용자에게 그대로 보인다)."""


# ── 경로·설정 파일 ─────────────────────────────────────────────────────────

def arachne_home() -> Path:
    return Path(os.environ.get("ARACHNE_HOME") or Path.home() / ".arachne")


def env_path() -> Path:
    return arachne_home() / "env"


def read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for raw in lines:
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip().strip("'\"")
    return out


def _restrict(path: Path, mode: int) -> None:
    """POSIX 에서만 권한을 좁힌다(윈도는 사용자 프로필 ACL 에 맡긴다)."""
    if os.name == "posix":
        os.chmod(path, mode)


def write_env(path: Path, values: dict[str, str]) -> None:
    """설정 파일을 원자적으로 쓴다 — 0600 으로 만든 임시 파일을 rename(토큰이 잠깐이라도 넓게 안 열림)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    _restrict(path.parent, stat.S_IRWXU)
    body = "# Arachne 사용자 설정 — arachne_setup.py 가 만든다. 토큰이 들어 있으니 공유하지 마세요.\n"
    body += "".join(f"{k}={v}\n" for k, v in values.items())
    tmp = path.with_name(path.name + ".tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    fd = os.open(tmp, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(body)
    _restrict(tmp, stat.S_IRUSR | stat.S_IWUSR)
    os.replace(tmp, path)


def ensure_user_config(port: int, enable_mcp: bool) -> dict[str, str]:
    """~/.arachne/env 를 만들거나 보강한다. 기존 토큰은 유지(재실행해도 MCP 등록이 안 깨짐)."""
    path = env_path()
    values = read_env(path)
    created = not values.get("ADMIN_TOKEN")
    if created:
        values["ADMIN_TOKEN"] = secrets.token_urlsafe(32)
    values["ARACHNE_PORT"] = str(port)
    values["ENABLE_MCP"] = "1" if enable_mcp else "0"
    write_env(path, values)
    say(f"  설정 파일: {path} ({'관리 토큰 새로 생성' if created else '기존 관리 토큰 유지'}, 소유자 전용 권한)")
    return values


# ── 외부 명령 ───────────────────────────────────────────────────────────────

def find_uv() -> str | None:
    # `uv run` 으로 실행되면 uv 가 자기 경로를 UV 환경 변수로 넘긴다.
    cand = os.environ.get("UV")
    if cand and Path(cand).exists():
        return cand
    found = shutil.which("uv")
    if found:
        return found
    exe = "uv.exe" if os.name == "nt" else "uv"
    for p in (Path.home() / ".local" / "bin" / exe, Path.home() / ".cargo" / "bin" / exe):
        if p.exists():
            return str(p)
    return None


def find_claude() -> str | None:
    found = shutil.which("claude")
    if found:
        return found
    exe = "claude.exe" if os.name == "nt" else "claude"
    p = Path.home() / ".local" / "bin" / exe
    return str(p) if p.exists() else None


def run(cmd: list[str], *, quiet: bool = False, secret: str | None = None) -> int:
    """명령 실행. secret 이 주어지면 화면 표기에서 가린다(값은 그대로 전달)."""
    shown = " ".join(cmd)
    if secret:
        shown = shown.replace(secret, "****")
    if not quiet:
        say(f"  $ {shown}")
    try:
        proc = subprocess.run(cmd, capture_output=quiet, text=True)
    except FileNotFoundError:
        return 127
    return proc.returncode


def tool_bin_dir(uv: str) -> Path | None:
    try:
        out = subprocess.run([uv, "tool", "dir", "--bin"], capture_output=True, text=True, check=True)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    return Path(out.stdout.strip())


def arachne_exe(uv: str) -> str | None:
    found = shutil.which("arachne")
    if found:
        return found
    d = tool_bin_dir(uv)
    if d:
        for name in ("arachne.exe", "arachne"):
            if (d / name).exists():
                return str(d / name)
    return None


# ── 설치 원본 ───────────────────────────────────────────────────────────────

def install_spec(source: str | None, ref: str, with_mcp: bool) -> str:
    """uv tool install 에 넘길 요구 사양. 로컬 경로/URL/깃 ref 를 지원."""
    extra = "[mcp]" if with_mcp else ""
    src = source or os.environ.get("ARACHNE_SOURCE")
    if src:
        p = Path(src).expanduser()
        if p.exists():
            return f"{PACKAGE}{extra} @ {p.resolve().as_uri()}"
        return f"{PACKAGE}{extra} @ {src}"
    return f"{PACKAGE}{extra} @ git+{REPO}@{ref}"


# ── MCP 등록 ────────────────────────────────────────────────────────────────

def mcp_url(base: str) -> str:
    return base.rstrip("/") + "/mcp/"


def register_claude(url: str, token: str, scope: str) -> bool:
    claude = find_claude()
    if not claude:
        warn("Claude Code(claude)가 없어 MCP 자동 등록을 건너뜁니다. 설치 후 이 명령을 다시 실행하세요:")
        warn("  macOS·Linux: curl -fsSL https://claude.ai/install.sh | bash")
        warn("  Windows    : irm https://claude.ai/install.ps1 | iex")
        return False
    run([claude, "mcp", "remove", MCP_NAME, "--scope", scope], quiet=True)
    rc = run(
        [claude, "mcp", "add", "--transport", "http", "--scope", scope, MCP_NAME, url,
         "--header", f"Authorization: Bearer {token}"],
        secret=token,
    )
    if rc != 0:
        warn("Claude Code 에 MCP 등록 실패 — 위 출력을 확인하세요.")
        return False
    say(f"  Claude Code 에 MCP '{MCP_NAME}' 등록({scope} 범위) → {url}")
    return True


def print_other_clients(url: str) -> None:
    """다른 MCP 클라이언트용 설정 예시(토큰 값 대신 자리표시)."""
    snippet = {"mcpServers": {MCP_NAME: {
        "type": "http", "url": url,
        "headers": {"Authorization": "Bearer <ADMIN_TOKEN — ~/.arachne/env 참조>"},
    }}}
    say("  다른 MCP 클라이언트(Cursor·Codex 등)는 아래 형식으로 등록하세요:")
    for line in json.dumps(snippet, ensure_ascii=False, indent=2).splitlines():
        say("    " + line)


def server_health(base: str, timeout: float = 3.0) -> bool:
    try:
        with urllib.request.urlopen(base.rstrip("/") + "/health", timeout=timeout) as r:
            return bool(r.status == 200)
    except (urllib.error.URLError, OSError, ValueError):
        return False


# ── 명령 ────────────────────────────────────────────────────────────────────

def cmd_setup(args: argparse.Namespace) -> int:
    uv = find_uv()
    if not uv:
        raise SetupError("uv 를 찾지 못했습니다. https://docs.astral.sh/uv/ 에서 설치한 뒤 다시 실행하세요.")
    with_mcp = not args.no_mcp

    say("[1/3] Arachne 프로그램 설치(uv tool)")
    spec = install_spec(args.source, args.ref, with_mcp)
    if run([uv, "tool", "install", "--force", "--python", TOOL_PYTHON, spec]) != 0:
        raise SetupError("프로그램 설치 실패 — 위 uv 출력을 확인하세요.")
    exe = arachne_exe(uv)
    if not exe:
        raise SetupError("설치는 됐지만 arachne 실행 파일을 찾지 못했습니다. `uv tool update-shell` 후 새 터미널에서 다시 실행하세요.")
    if not shutil.which("arachne"):
        warn(f"arachne 가 PATH 에 없습니다 — `{uv} tool update-shell` 실행 후 터미널을 새로 여세요. (지금 경로: {exe})")

    say("[2/3] 사용자 설정")
    values = ensure_user_config(args.port, with_mcp)

    say("[3/3] MCP 등록")
    base = f"http://127.0.0.1:{args.port}"
    if not with_mcp:
        say("  --no-mcp: 건너뜀")
    elif args.no_claude:
        print_other_clients(mcp_url(base))
    else:
        register_claude(mcp_url(base), values["ADMIN_TOKEN"], args.scope)
        print_other_clients(mcp_url(base))

    say("")
    say("완료. 서버 기동:  arachne serve")
    say(f"  WebUI : {base}/ui  (기동 시 콘솔에 토큰이 붙은 접속 URL 이 나옵니다)")
    if with_mcp:
        say(f"  MCP   : {mcp_url(base)}  (서버가 떠 있어야 연결됩니다)")
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    base = args.server.rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise SetupError("--server 는 http:// 또는 https:// 로 시작해야 합니다.")
    if base.startswith("http://") and not base.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]")):
        warn("원격 서버를 http 로 연결합니다 — 토큰이 평문으로 오갑니다. HTTPS 주소를 쓰세요.")
    token = os.environ.get("ARACHNE_TOKEN") or ""
    if not token:
        if not sys.stdin.isatty():
            raise SetupError("토큰을 입력받을 터미널이 없습니다. ARACHNE_TOKEN 환경 변수로 넘기세요.")
        token = getpass.getpass("Arachne 관리 토큰(화면에 표시되지 않음): ").strip()
    if not token:
        raise SetupError("토큰이 비었습니다.")
    if not server_health(base):
        warn(f"{base}/health 응답이 없습니다 — 서버가 꺼져 있어도 등록은 진행합니다.")
    if args.no_claude:
        print_other_clients(mcp_url(base))
        return 0
    return 0 if register_claude(mcp_url(base), token, args.scope) else 1


def cmd_status(args: argparse.Namespace) -> int:
    uv = find_uv()
    exe = arachne_exe(uv) if uv else None
    values = read_env(env_path())
    port = int(values.get("ARACHNE_PORT") or DEFAULT_PORT)
    base = f"http://127.0.0.1:{port}"
    claude = find_claude()
    registered = False
    if claude:
        registered = run([claude, "mcp", "get", MCP_NAME], quiet=True) == 0
    rows = [
        ("uv", uv or "없음"),
        ("arachne", exe or "미설치"),
        ("설정 파일", f"{env_path()} ({'토큰 있음' if values.get('ADMIN_TOKEN') else '없음'})"),
        ("서버", f"{base} — {'응답함' if server_health(base) else '꺼져 있음'}"),
        ("Claude Code", claude or "없음"),
        ("MCP 등록", "등록됨" if registered else "미등록"),
    ]
    for k, v in rows:
        say(f"  {k:<11}: {v}")
    return 0 if exe else 1


def cmd_uninstall(args: argparse.Namespace) -> int:
    uv = find_uv()
    if uv:
        run([uv, "tool", "uninstall", PACKAGE])
    claude = find_claude()
    if claude:
        for scope in ("user", "local", "project"):
            run([claude, "mcp", "remove", MCP_NAME, "--scope", scope], quiet=True)
        say(f"  Claude Code MCP '{MCP_NAME}' 등록 제거")
    if args.purge:
        home = arachne_home()
        if home.exists():
            shutil.rmtree(home)
            say(f"  {home} 삭제(수집 데이터·설정·토큰)")
    else:
        say(f"  데이터·설정은 남겨 둠: {arachne_home()} (지우려면 --purge)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="arachne_setup", description="Arachne 설치기")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("setup", help="프로그램 설치 + 설정 + MCP 등록")
    s.add_argument("--ref", default=DEFAULT_REF, help=f"설치할 깃 ref(태그·브랜치·커밋, 기본 {DEFAULT_REF})")
    s.add_argument("--source", default=None, help="설치 원본(로컬 경로·URL). 기본은 GitHub 저장소")
    s.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"서버 포트(기본 {DEFAULT_PORT})")
    s.add_argument("--no-mcp", action="store_true", help="MCP 를 켜지 않음(프로그램만 설치)")
    s.add_argument("--no-claude", action="store_true", help="Claude Code 자동 등록 생략(설정 예시만 출력)")
    s.add_argument("--scope", default="user", choices=["user", "local", "project"], help="Claude Code 등록 범위")
    s.set_defaults(func=cmd_setup)

    m = sub.add_parser("mcp", help="이미 떠 있는 서버를 MCP 로만 등록(토큰은 화면 입력/ARACHNE_TOKEN)")
    m.add_argument("--server", required=True, help="Arachne 서버 주소(예: https://arachne.example.org)")
    m.add_argument("--no-claude", action="store_true", help="Claude Code 자동 등록 생략(설정 예시만 출력)")
    m.add_argument("--scope", default="user", choices=["user", "local", "project"], help="Claude Code 등록 범위")
    m.set_defaults(func=cmd_mcp)

    st = sub.add_parser("status", help="설치·서버·MCP 등록 상태")
    st.set_defaults(func=cmd_status)

    u = sub.add_parser("uninstall", help="프로그램·MCP 등록 제거")
    u.add_argument("--purge", action="store_true", help="~/.arachne(데이터·설정·토큰)까지 삭제")
    u.set_defaults(func=cmd_uninstall)
    return p


def main(argv: list[str] | None = None) -> int:
    if os.name == "nt":  # 한글 출력이 cp949 콘솔에서 깨지지 않게
        for stream in (sys.stdout, sys.stderr):
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure:
                reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except SetupError as e:
        print(f"\n[멈춤] {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n[취소됨]", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
