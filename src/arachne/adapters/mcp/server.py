# -*- coding: utf-8 -*-
"""MCP 서버 실제 등록(D-mcp, `specs/18` Phase6).

`adapters/mcp/tools.py`의 S0/S1 함수(list_sessions·list_recipes·run_recipe·get_result·connect·
action·disconnect)를 FastMCP 도구로 노출한다. `mcp` SDK는 opt-in 의존성(`arachne[mcp]`)이라 이
모듈은 함수 내부에서만 import한다 — 미설치 설치본에서 `main.py` 임포트가 깨지면 안 된다.

에이전트 제어는 **봇 회피·대량 스크래핑이 비목표**다(`specs/18` §0). 여기서 노출하는 도구는
`tools.py`가 이미 강제하는 가드(host allowlist 기본 거부·동시성 상한·rate-limit·op TTL·
script/eval 미노출)를 그대로 물려받는다 — 이 계층은 순수 트랜스포트/등록일 뿐 가드 로직을
중복하지 않는다.
"""
from typing import Any, Dict, List


def _sdk_server_class() -> tuple[Any, int] | None:
    """설치된 mcp SDK의 서버 클래스와 메이저 버전. 미설치/비호환이면 None.

    mcp 2.x에서 `FastMCP`가 `mcp.server.mcpserver.MCPServer`로 바뀌고 전송 설정(경로·
    transport_security)이 `streamable_http_app()` 인자로 옮겨졌다. `uv tool install`은
    uv.lock을 쓰지 않아 새 설치본엔 최신 2.x가 깔리므로 두 메이저를 모두 지원한다.
    """
    try:
        from mcp.server.mcpserver import MCPServer

        return MCPServer, 2
    except ImportError:
        pass
    try:
        from mcp.server.fastmcp import FastMCP  # type: ignore[attr-defined,unused-ignore]  # mcp 1.x

        return FastMCP, 1
    except ImportError:
        return None


def is_mcp_available() -> bool:
    """`mcp` SDK(arachne[mcp] extra) 설치 여부(1.x·2.x)."""
    return _sdk_server_class() is not None


def mcp_unavailable_reason() -> str:
    """MCP를 못 켜는 이유(기동 로그용). 조용히 꺼지면 사용자가 원인을 모른다."""
    try:
        import mcp  # noqa: F401
    except ImportError:
        return "mcp SDK 미설치 — `uv tool install 'arachne[mcp]'` 또는 `uv sync --extra mcp`"
    return "설치된 mcp SDK에서 서버 클래스를 찾지 못함(지원: mcp 1.x FastMCP · 2.x MCPServer)"


_NAME = "arachne"
_INSTRUCTIONS = (
    "ArachneControl — 사용자가 북마크릿으로 연결해 둔 실제 브라우저 탭을 조종해 데이터를 모은다.\n"
    "순서: list_sessions(연결된 탭과 op 찾기) -> connect(op) -> action {\"action\":\"observe\"}"
    "(페이지 구조·셀렉터 후보) -> action click/wait/extract (각 호출이 탭의 결과를 기다려 돌려줌) "
    "-> disconnect. 저장된 레시피는 list_recipes/run_recipe.\n"
    "탭이 없으면(list_sessions 가 빈 목록) 사용자에게 대상 페이지에서 북마크릿을 눌러 달라고 한다. "
    "host allowlist·동시성·액션 간격(1.5초)·op TTL 이 서버에서 강제되고, script/eval 류 임의 코드 실행은 없다."
)


def _transport_security() -> Any:
    """SDK 의 정적 DNS-rebinding 검사(Host/Origin)는 끈다 — 같은 검사를 상위 게이트가 동적으로 한다.

    SDK 는 허용 호스트를 앱 구성 시점에 고정한다. 그런데 ENABLE_TUNNEL 의 공개 주소
    (trycloudflare)는 기동 *후* 정해지고 재시작마다 바뀌어, https 로 연 `/mcp` 가 전부
    421 로 거부됐다. 그래서 Host/Origin 검사는 `main._mcp_host_allowed` 가 요청마다
    localhost·PUBLIC_URL·현재 터널 주소 기준으로 하고, 인증은 `_mcp_request_authorized` 가 한다.
    """
    from mcp.server.transport_security import TransportSecuritySettings

    return TransportSecuritySettings(enable_dns_rebinding_protection=False)


def build_mcp_app() -> tuple[Any, Any] | None:
    """(서버, ASGI 앱) 반환 — 서버의 `session_manager.run()`을 호스트 lifespan이 연다.

    ASGI 앱은 main.py에서 `/mcp`에 마운트되므로 SDK 내부 경로는 "/"로 둔다(기본 `/mcp`면
    `/mcp/mcp`가 되어 404). 미설치/비호환이면 None.
    """
    found = _sdk_server_class()
    if found is None:
        return None
    cls, major = found
    if major >= 2:
        server = cls(name=_NAME, instructions=_INSTRUCTIONS)
        _register_tools(server)
        asgi = server.streamable_http_app(
            streamable_http_path="/", transport_security=_transport_security()
        )
    else:
        server = cls(
            name=_NAME,
            instructions=_INSTRUCTIONS,
            streamable_http_path="/",
            transport_security=_transport_security(),
        )
        _register_tools(server)
        asgi = server.streamable_http_app()
    return server, asgi


def build_mcp_server() -> Any:
    """하위호환: 서버 인스턴스만 반환(도구 등록 확인용). 미설치면 None."""
    built = build_mcp_app()
    return built[0] if built else None


def _tool_error_cls() -> Any:
    """SDK의 ToolError — 이 예외의 메시지만 클라이언트에 그대로 전달된다(2.x는 그 밖의
    예외를 'Error executing tool'로 가린다). 정책 거부 사유를 에이전트가 볼 수 있게 쓴다."""
    try:
        from mcp.server.mcpserver.exceptions import ToolError
    except ImportError:
        from mcp.server.fastmcp.exceptions import ToolError  # type: ignore[no-redef,assignment,unused-ignore]  # mcp 1.x
    return ToolError


def _register_tools(server: Any) -> None:
    """S0/S1 도구 등록 — 가드는 tools.py가 강제, 여기는 트랜스포트 등록만."""
    from arachne.adapters.mcp import tools as mcp_tools
    from arachne.api.deps import get_repo

    tool_error = _tool_error_cls()

    async def _call(coro: Any) -> Any:
        try:
            return await coro
        except mcp_tools.MCPPolicyError as e:
            raise tool_error(f"정책 거부: {e}") from e

    @server.tool()
    async def list_recipes(site_id: str | None = None) -> List[Dict[str, Any]]:
        """저장된 레시피 목록(읽기전용). site_id 생략 시 전부 — 각 행의 host 로 대상 탭과 맞춘다."""
        return await _call(mcp_tools.list_recipes(site_id, repo=get_repo()))

    @server.tool()
    async def run_recipe(op: str, recipe_id: str) -> Dict[str, Any]:
        """저장된 레시피를 실행한다 — host allowlist 통과분만, 액션은 새로 생성하지 않는다(S2)."""
        return await _call(mcp_tools.run_recipe(op, recipe_id, repo=get_repo()))

    @server.tool()
    async def list_sessions() -> List[Dict[str, Any]]:
        """지금 연결된 브라우저 탭 목록(op·탭 주소·held_by_mcp). 여기서 op 를 고른다(읽기전용)."""
        return await _call(mcp_tools.list_sessions())

    @server.tool()
    async def get_result(op: str) -> Dict[str, Any]:
        """op 세션 상태와 마지막 실행 결과를 본다(S0, 읽기전용).

        action 은 보통 결과를 직접 돌려주므로, 이 도구는 action 이 done=false 였거나
        run_recipe 뒤에 쓴다. 마지막 결과는 `last_result`, 마지막 extract 는 `last_extract`.
        `connected` 는 탭이 최근 30초 안에 폴링했는지다.
        """
        return await _call(mcp_tools.get_result(op))

    @server.tool()
    async def connect(op: str, host: str | None = None) -> Dict[str, Any]:
        """op 세션을 점유한다(S1 진입). host를 생략하면 그 op의 최근 수집 이력에서 자동 유도."""
        return await _call(mcp_tools.connect(op, host, repo=get_repo()))

    @server.tool()
    async def action(op: str, spec: Dict[str, Any], wait_s: float = 10.0) -> Dict[str, Any]:
        """연결된 탭에서 액션 1개를 실행하고 결과를 기다려 돌려준다(S1). connect 다음에만 쓸 수 있다.

        반환: {"done": true, "result": {...}} — 탭이 wait_s(최대 30초) 안에 회신하지 않으면
        done=false. 액션 사이 최소 간격은 1.5초다. spec 은 `action` 키로 종류를 고른다:
        - {"action": "observe"} — 페이지 구조 요약: lists(반복 요소 묶음 selector·count·sample),
          buttons(selector·matches·text), inputs, headings. 셀렉터를 모를 때 먼저 부른다.
        - {"action": "extract", "selector": "a.name", "fields": ["text", "href"]}
          fields: "text"(보이는 글자) · "href" · "value"(입력값) · 그 밖의 이름은 그 속성값.
          결과: count(일치 요소 수)·items·sample(앞 40개).
        - {"action": "click", "selector": "#more"} — 일치하는 첫 요소. 결과 found·dom_delta
        - {"action": "wait", "ms": 500} 또는 {"action": "wait", "until": ".item"}
        - {"action": "scroll", "to": "bottom"} · {"action": "scroll", "by": 800}
        - {"action": "hover", "selector": "..."} · {"action": "type", "selector": "input", "text": "..."}
        """
        return await _call(mcp_tools.action(op, spec, wait_s, repo=get_repo()))

    @server.tool()
    async def disconnect(op: str) -> Dict[str, Any]:
        """op 세션을 반납한다(S1 종료)."""
        return await _call(mcp_tools.disconnect(op))
