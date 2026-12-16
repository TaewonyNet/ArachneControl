"""`arachne` 콘솔 명령 — 설치본(`uv tool install`)에서 서버를 바로 띄운다.

    arachne serve [--host 127.0.0.1] [--port 8000]
    arachne info
    arachne --version

설정은 환경 변수가 먼저이고, 없으면 사용자 설정 파일 `~/.arachne/env`(`ARACHNE_HOME`으로
변경)를 읽는다. 설치 스크립트(`install/arachne_setup.py`)가 이 파일에 관리 토큰을 만들어
두므로 재기동해도 토큰이 바뀌지 않고, 등록된 MCP 클라이언트가 계속 붙는다.
DB 기본 위치도 작업 디렉터리가 아니라 `~/.arachne/arachne.db`다.

★ `arachne.config.settings`는 import 시점에 환경을 읽는다 — 그래서 이 모듈은 환경을
다 채운 뒤에야 서버 모듈을 import한다(맨 위에서 import 금지).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from arachne import __version__
from arachne.domain.mcp_policy import DEFAULT_HOSTS as DEFAULT_MCP_HOSTS


def arachne_home() -> Path:
    """사용자 데이터·설정 디렉터리(`ARACHNE_HOME`, 기본 `~/.arachne`)."""
    return Path(os.environ.get("ARACHNE_HOME") or Path.home() / ".arachne")


def env_file() -> Path:
    return arachne_home() / "env"


def read_env_file(path: Path) -> dict[str, str]:
    """`KEY=VALUE` 줄만 읽는다(주석·빈 줄 무시, 값의 양끝 따옴표 제거). 없으면 빈 dict."""
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return out
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        out[key] = value.strip().strip("'\"")
    return out


def apply_user_env() -> None:
    """`~/.arachne/env`를 환경에 채운다(이미 있는 환경 변수는 덮지 않음) + DB 기본 위치."""
    for key, value in read_env_file(env_file()).items():
        os.environ.setdefault(key, value)
    if "DB_URL" not in os.environ:
        home = arachne_home()
        home.mkdir(parents=True, exist_ok=True)
        os.environ["DB_URL"] = f"sqlite:///{(home / 'arachne.db').as_posix()}"


def _cmd_serve(args: argparse.Namespace) -> int:
    apply_user_env()
    port = args.port or int(os.environ.get("ARACHNE_PORT") or 8000)
    os.environ["ARACHNE_PORT"] = str(port)  # 기동 배너·터널이 같은 포트를 쓰게
    if args.no_ui:
        os.environ["ENABLE_UI"] = "0"  # 헤드리스: API·MCP 만(설정 파일의 ENABLE_UI 보다 우선)
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(
            f"⚠ {args.host} 로 바인딩 — 같은 네트워크에서 접근 가능합니다. "
            "관리 토큰을 반드시 유지하고, 외부 공개는 HTTPS 리버스 프록시(PUBLIC_URL) 뒤에서만 하세요.",
            file=sys.stderr,
        )
    import uvicorn

    # 라이브 세션·큐가 프로세스 메모리라 워커 1개 고정(README '한계' 참조).
    uvicorn.run("arachne.main:app", host=args.host, port=port, workers=1, log_level="info")
    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    apply_user_env()
    port = getattr(args, "port", 0) or int(os.environ.get("ARACHNE_PORT") or 8000)
    has_token = bool(os.environ.get("ADMIN_TOKEN"))
    print(f"arachne {__version__}")
    print(f"  설정 파일 : {env_file()}{'' if env_file().exists() else ' (없음)'}")
    print(f"  DB        : {os.environ['DB_URL']}")
    ui_on = os.environ.get("ENABLE_UI", "1").strip().lower() not in ("0", "false", "no", "off", "")
    print(f"  WebUI     : {'http://127.0.0.1:%d/ui' % port if ui_on else '꺼짐(ENABLE_UI=0) — API·MCP 만'}")
    print(f"  MCP       : http://127.0.0.1:{port}/mcp/  (ENABLE_MCP={os.environ.get('ENABLE_MCP', '0')})")
    print(f"  MCP 허용  : {os.environ.get('MCP_HOST_ALLOWLIST', DEFAULT_MCP_HOSTS + ' (기본)') or '없음(전부 거부)'}")
    print(f"  관리 토큰 : {'설정 파일에 고정됨' if has_token else '기동 때마다 새로 생성(고정하려면 ADMIN_TOKEN)'}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="arachne", description="Arachne 데이터 수집 서버")
    p.add_argument("--version", action="version", version=f"arachne {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="서버 기동(WebUI /ui, MCP /mcp)")
    s.add_argument("--host", default="127.0.0.1", help="바인딩 주소(기본 127.0.0.1 — 로컬 전용)")
    s.add_argument("--port", type=int, default=0, help="포트(기본 ARACHNE_PORT 또는 8000)")
    s.add_argument("--no-ui", action="store_true",
                   help="관리 WebUI 끄기 — API·MCP 만(에이전트·스크립트 전용). ENABLE_UI=0 과 같다")
    s.set_defaults(func=_cmd_serve)
    i = sub.add_parser("info", help="설정·주소 요약(토큰 값은 출력하지 않음)")
    i.add_argument("--port", type=int, default=0, help="serve 를 다른 포트로 띄웠다면 그 포트(기본 ARACHNE_PORT 또는 8000)")
    i.set_defaults(func=_cmd_info)
    return p


_WINDOWS = os.name == "nt"


def _utf8_stdio() -> None:
    """Windows 에서 콘솔·파이프 인코딩이 cp1252 등이면 한글 출력(info·기동 배너)이 UnicodeEncodeError 로
    죽는다(설치 스모크 실측). 설치기(install/arachne_setup.py)와 같은 방식으로 UTF-8 로 바꾼다."""
    if not _WINDOWS:
        return
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure:
            reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
