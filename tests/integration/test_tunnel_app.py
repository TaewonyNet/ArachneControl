"""터널·공개 주소가 앱 응답(/status·loader.js·관리 UI)에 반영되는지 — 앱을 띄워 보는 medium 테스트.

TunnelManager 자체(프로세스 mock·URL 파싱)는 tests/unit/test_tunnel_manager.py.
"""
from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest



@pytest.mark.asyncio
async def test_status_base_url_reflects_public_url_GT_public_url_config():
    """GT-public-url-config: PUBLIC_URL 설정 시 /status 응답 base_url이 해당 값."""
    import os
    from fastapi.testclient import TestClient
    from arachne.main import app
    from arachne.config import settings

    settings.PUBLIC_URL = "https://test-tunnel.example.com"
    settings.DISABLE_TUNNEL = True
    settings.DB_URL = "sqlite:///test_tunnel_status.db"

    try:
        with TestClient(app) as client:
            resp = client.get("/status")
        assert resp.status_code == 200
        data = resp.json()
        assert data["base_url"] == "https://test-tunnel.example.com"
        assert data["tunnel_mode"] == "static"
    finally:
        settings.PUBLIC_URL = ""
        settings.DISABLE_TUNNEL = False
        settings.DB_URL = "sqlite:///arachne.db"
        for f in ["test_tunnel_status.db", "test_tunnel_status.db-wal", "test_tunnel_status.db-shm"]:
            if os.path.exists(f):
                os.remove(f)


@pytest.mark.asyncio
async def test_tunnel_nonblocking_health_GT_tunnel_nonblocking():
    """GT-tunnel-nonblocking: 모드 3 기동 시(터널 pending) /health 200 즉시 반환 단언."""
    import os
    from fastapi.testclient import TestClient
    from arachne.main import app
    from arachne.config import settings

    mock_stdout = AsyncMock()
    async def infinite_readline():
        await asyncio.sleep(100)
        return b""
    mock_stdout.readline = infinite_readline

    mock_proc = MagicMock()
    mock_proc.stdout = mock_stdout
    mock_proc.send_signal = MagicMock()
    mock_proc.wait = AsyncMock(return_value=0)

    settings.ENABLE_TUNNEL = True   # 임시 터널 명시 opt-in(새 모델: 기본 OFF)
    settings.DISABLE_TUNNEL = False
    settings.PUBLIC_URL = ""
    settings.DB_URL = "sqlite:///test_tunnel_nonblocking.db"

    try:
        with patch("shutil.which", return_value="/usr/bin/cloudflared"), \
             patch("asyncio.create_subprocess_exec", return_value=mock_proc):
            with TestClient(app) as client:
                await asyncio.sleep(0)
                resp = client.get("/health")
                assert resp.status_code == 200
                assert resp.json() == {"status": "ok"}
    finally:
        settings.ENABLE_TUNNEL = False
        settings.DISABLE_TUNNEL = False
        settings.PUBLIC_URL = ""
        settings.DB_URL = "sqlite:///arachne.db"
        for f in ["test_tunnel_nonblocking.db", "test_tunnel_nonblocking.db-wal", "test_tunnel_nonblocking.db-shm"]:
            if os.path.exists(f):
                os.remove(f)


def test_loader_js_uses_app_state_base_url_GT_loader_baseurl():
    """GT-loader-baseurl: app.state.base_url 설정 시 loader.js에 해당 origin 포함."""
    from fastapi.testclient import TestClient
    from arachne.main import app
    with TestClient(app) as client:
        app.state.base_url = "https://t.example.com"
        resp = client.get("/agent/loader.js?op=test-op")
    assert resp.status_code == 200
    assert "https://t.example.com" in resp.text


def test_loader_js_fallback_without_base_url_GT_loader_baseurl():
    """GT-loader-baseurl: app.state.base_url=None이면 request origin 폴백."""
    from fastapi.testclient import TestClient
    from arachne.main import app
    with TestClient(app) as client:
        app.state.base_url = None
        resp = client.get("/agent/loader.js?op=test-op")
    assert resp.status_code == 200
    assert "http://testserver" in resp.text


def test_admin_ui_contains_tunnel_status_element_GT_tunnel_webui():
    """GT-tunnel-webui: 관리 WebUI HTML에 #tunnelStatus 요소 존재 단언."""
    from fastapi.testclient import TestClient
    from arachne.main import app
    from arachne.config import settings
    settings.DISABLE_TUNNEL = True
    with TestClient(app) as client:
        resp = client.get("/ui")
        ui = resp.text + client.get("/ui/app.js").text  # 화면 + 그 스크립트
    assert resp.status_code == 200
    assert 'id="tunnelStatus"' in ui
    for mode in ("pending:", "connected:", "static:", "disabled:", "missing:"):
        assert mode in ui
    assert 'timeout:' in ui
