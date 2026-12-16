"""관리 WebUI — 정적 파일(src/arachne/ui/)을 준다. 기능은 전부 서버 API 에 있고 UI 는 그 클라이언트다.

`ENABLE_UI=0`(또는 `arachne serve --no-ui`)이면 404 — 서버는 API·MCP 만(헤드리스). 요청마다 설정을 다시
읽는다(테스트·재구성에서도 일관). 파일은 정해진 이름만 준다(경로 조작 불가). 스크립트에는 비밀이 없어
인증 없이 준다 — 관리 API 호출은 브라우저에 저장된 토큰을 헤더로 붙인다(tokHeaders).
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from arachne.config import settings

router = APIRouter()

UI_DIR = Path(__file__).resolve().parents[2] / "ui"
_FILES = {
    "": ("index.html", "text/html; charset=utf-8"),
    "schema.js": ("schema.js", "application/javascript; charset=utf-8"),
    "app.js": ("app.js", "application/javascript; charset=utf-8"),
}


def _serve(name: str) -> FileResponse:
    if not settings.ENABLE_UI:
        raise HTTPException(status_code=404, detail="관리 UI 꺼짐(ENABLE_UI=0) — API·MCP 만 제공")
    entry = _FILES.get(name)
    if entry is None:
        raise HTTPException(status_code=404)
    filename, media = entry
    # 재빌드한 UI 가 캐시 때문에 옛 버전으로 남지 않게(로더와 같은 정책).
    return FileResponse(UI_DIR / filename, media_type=media, headers={"Cache-Control": "no-store"})


@router.get("/ui")
async def ui_index() -> FileResponse:
    """GET /ui — 관리 WebUI."""
    return _serve("")


@router.get("/ui/{name}")
async def ui_asset(name: str) -> FileResponse:
    """GET /ui/schema.js · /ui/app.js — UI 스크립트(tsc 산출물)."""
    return _serve(name)
