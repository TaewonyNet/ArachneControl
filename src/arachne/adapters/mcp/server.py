# -*- coding: utf-8 -*-
"""MCP 서버 실제 등록(D-mcp, `specs/18` Phase6).

`adapters/mcp/tools.py`의 S0/S1 함수(list_recipes·run_recipe·get_result·connect·action·
disconnect)를 FastMCP 도구로 노출한다. `mcp` SDK는 opt-in 의존성(`arachne[mcp]`)이라 이
모듈은 함수 내부에서만 import한다 — 미설치 설치본에서 `main.py` 임포트가 깨지면 안 된다.

에이전트 제어는 **봇 회피·대량 스크래핑이 비목표**다(`specs/18` §0). 여기서 노출하는 도구는
`tools.py`가 이미 강제하는 가드(host allowlist 기본 거부·동시성 상한·rate-limit·op TTL·
script/eval 미노출)를 그대로 물려받는다 — 이 계층은 순수 트랜스포트/등록일 뿐 가드 로직을
중복하지 않는다.
"""
from typing import Any, Dict, List


def is_mcp_available() -> bool:
    """`mcp` SDK(arachne[mcp] extra) 설치 여부."""
    try:
        import mcp.server.fastmcp  # noqa: F401
    except ImportError:
        return False
    return True


def build_mcp_server() -> Any:
    """FastMCP 서버 인스턴스를 구성해 반환. `mcp` 미설치면 None(호출자가 로그+skip)."""
    if not is_mcp_available():
        return None

    from mcp.server.fastmcp import FastMCP

    from arachne.adapters.mcp import tools as mcp_tools
    from arachne.api.deps import get_repo

    server: Any = FastMCP(
        name="arachne",
        # 이 서브앱은 main.py에서 `app.mount("/mcp", ...)`로 마운트된다 — FastMCP 내부
        # 라우트를 "/"에 두어야 최종 경로가 정확히 `/mcp`(+trailing slash)가 된다.
        # 기본값(`/mcp`)을 그대로 두면 마운트 경로와 합쳐져 `/mcp/mcp`가 되어 404가 난다.
        streamable_http_path="/",
        instructions=(
            "ArachneControl 라이브 수집 파이프를 제어하는 도구. S0(읽기전용: list_recipes/"
            "get_result) -> S1(단발 액션: connect/action/disconnect) -> S2(레시피 실행: "
            "run_recipe). host allowlist·동시성·rate-limit·op TTL이 서버측에서 강제되며, "
            "script/eval류 임의 코드 실행은 노출되지 않는다."
        ),
    )

    @server.tool()
    async def list_recipes(site_id: str) -> List[Dict[str, Any]]:
        """지정 site_id에 귀속된 저장된 레시피 목록을 조회한다(S0, 읽기전용)."""
        return await mcp_tools.list_recipes(site_id, repo=get_repo())

    @server.tool()
    async def run_recipe(op: str, recipe_id: str) -> Dict[str, Any]:
        """저장된 레시피를 실행한다 — host allowlist 통과분만, 액션은 새로 생성하지 않는다(S2)."""
        return await mcp_tools.run_recipe(op, recipe_id, repo=get_repo())

    @server.tool()
    async def get_result(op: str) -> Dict[str, Any]:
        """지정 op(북마크릿 주체)의 최신 세션 상태·결과를 조회한다(S0, 읽기전용)."""
        return await mcp_tools.get_result(op)

    @server.tool()
    async def connect(op: str, host: str | None = None) -> Dict[str, Any]:
        """op 세션을 점유한다(S1 진입). host를 생략하면 그 op의 최근 수집 이력에서 자동 유도."""
        return await mcp_tools.connect(op, host, repo=get_repo())

    @server.tool()
    async def action(op: str, spec: Dict[str, Any]) -> Dict[str, Any]:
        """화이트리스트 통과 단발 액션 1개를 발행한다(S1). connect 이후에만 허용."""
        return await mcp_tools.action(op, spec)

    @server.tool()
    async def disconnect(op: str) -> Dict[str, Any]:
        """op 세션을 반납한다(S1 종료)."""
        return await mcp_tools.disconnect(op)

    return server
