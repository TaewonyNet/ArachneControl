"""GT-ui-toggle: 관리 UI 는 켜고 끌 수 있다(ENABLE_UI). 꺼도 기능(API·MCP·튜토리얼 샘플)은 그대로."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from arachne.config import settings
from arachne.main import app


@pytest.fixture()
def ui_enabled(monkeypatch: pytest.MonkeyPatch):
    def _set(on: bool) -> None:
        monkeypatch.setattr(settings, "ENABLE_UI", on)
    return _set


def test_ui_served_as_files_when_enabled_GT_ui_toggle(ui_enabled) -> None:
    """GT-ui-toggle: 켜면 /ui(HTML)와 그 스크립트(/ui/schema.js·/ui/app.js)를 준다. 스크립트는 인증 없이(비밀 없음)."""
    ui_enabled(True)
    with TestClient(app) as client:
        html = client.get("/ui")
        assert html.status_code == 200 and 'src="/ui/app.js"' in html.text
        for name, marker in (("schema.js", "ACTION_SCHEMA"), ("app.js", "function loadData")):
            r = client.get(f"/ui/{name}")
            assert r.status_code == 200 and "javascript" in r.headers["content-type"] and marker in r.text
        assert client.get("/ui/../main.py").status_code == 404
        assert client.get("/ui/index.ts").status_code == 404


def test_ui_off_keeps_api_GT_ui_toggle(ui_enabled) -> None:
    """GT-ui-toggle: 끄면 /ui·스크립트는 404, API·튜토리얼 샘플 상점은 그대로 동작."""
    ui_enabled(False)
    with TestClient(app) as client:
        assert client.get("/ui").status_code == 404
        assert client.get("/ui/app.js").status_code == 404
        assert client.post("/agent/operators", json={"label": "headless"}).status_code == 200
        assert client.get("/tutorial/shop.html").status_code == 200
        assert client.get("/status").json()["ui_enabled"] is False
