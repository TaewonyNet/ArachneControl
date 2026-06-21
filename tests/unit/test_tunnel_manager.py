"""TunnelManager 단위 테스트 — specs/21_tunnel.md.

실 cloudflared 없이 subprocess mock으로만 검증(CI 안전).
"""
from __future__ import annotations

import sys
import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from arachne.adapters.tunnel import TunnelManager, parse_tunnel_url


# ---------------------------------------------------------------------------
# GT-tunnel-extract: parse_tunnel_url — stdout mock → BASE_URL 파싱
# ---------------------------------------------------------------------------

def test_parse_tunnel_url_extracts_trycloudflare_GT_tunnel_extract():
    """GT-tunnel-extract: cloudflared 표준 출력에서 trycloudflare URL을 정확히 추출."""
    sample = (
        "2026-06-14T00:00:00Z INF +-----------------------------------------+\n"
        "2026-06-14T00:00:00Z INF |  Your quick Tunnel has been created!     |\n"
        "2026-06-14T00:00:00Z INF |  https://loud-frog-99.trycloudflare.com  |\n"
        "2026-06-14T00:00:00Z INF +-----------------------------------------+\n"
    )
    url = parse_tunnel_url(sample)
    assert url == "https://loud-frog-99.trycloudflare.com"


def test_parse_tunnel_url_none_for_non_trycloudflare_GT_tunnel_extract():
    """GT-tunnel-extract: 일반 URL(nate 등)은 추출되지 않아야 함(오탐 방지)."""
    assert parse_tunnel_url("https://m.news.nate.com/section") is None
    assert parse_tunnel_url("2026 INF Requesting new quick Tunnel...") is None


@pytest.mark.asyncio
async def test_tunnel_manager_start_extracts_url_GT_tunnel_extract():
    """GT-tunnel-extract: TunnelManager.start_background()가 subprocess 출력에서 BASE_URL을 추출하여 state에 반영."""
    url_line = b"2026-06-14 INF |  https://abc-def-999.trycloudflare.com  |\n"

    mock_stdout = AsyncMock()
    mock_stdout.readline = AsyncMock(side_effect=[url_line, b""])

    mock_proc = MagicMock()
    mock_proc.stdout = mock_stdout
    mock_proc.send_signal = MagicMock()
    mock_proc.wait = AsyncMock(return_value=0)

    class MockState:
        def __init__(self):
            self.base_url = None
            self.tunnel_mode = "pending"

    state = MockState()

    with patch("shutil.which", return_value="/usr/bin/cloudflared"), \
         patch("asyncio.create_subprocess_exec", return_value=mock_proc):
        manager = TunnelManager()
        await manager.start_background(state, port=8000, wait_secs=10)

    assert state.base_url == "https://abc-def-999.trycloudflare.com"
    assert state.tunnel_mode == "connected"


# ---------------------------------------------------------------------------
# GT-disable-tunnel: DISABLE_TUNNEL=true → 터널 미시작
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_tunnel_not_started_when_cloudflared_missing_GT_disable_tunnel():
    """GT-disable-tunnel: cloudflared 미설치 시 state.tunnel_mode='missing' (서버 중단 없음)."""
    class MockState:
        def __init__(self):
            self.base_url = None
            self.tunnel_mode = "pending"

    state = MockState()

    with patch("shutil.which", return_value=None):
        manager = TunnelManager()
        await manager.start_background(state, port=8000, wait_secs=5)
    assert state.base_url is None
    assert state.tunnel_mode == "missing"


@pytest.mark.asyncio
async def test_tunnel_manager_stop_terminates_process_GT_disable_tunnel():
    """GT-disable-tunnel: stop() 호출 시 서브프로세스 SIGTERM 전송 후 정리."""
    import signal as _signal

    mock_proc = MagicMock()
    mock_proc.send_signal = MagicMock()
    mock_proc.wait = AsyncMock(return_value=0)

    manager = TunnelManager()
    manager._proc = mock_proc  # type: ignore[assignment]

    await manager.stop()

    mock_proc.send_signal.assert_called_once_with(_signal.SIGTERM)
    assert manager._proc is None


# ---------------------------------------------------------------------------
# GT-public-url-config: PUBLIC_URL 설정 → /status.base_url 반영
# ---------------------------------------------------------------------------

def test_public_url_config_validation_rejects_no_scheme_GT_public_url_config():
    """GT-public-url-config: 스킴 없는 PUBLIC_URL → ValueError(기동 실패 보장)."""
    from pydantic import ValidationError
    from arachne.config import Settings

    with pytest.raises((ValueError, ValidationError)):
        Settings(PUBLIC_URL="example.com")  # type: ignore[call-arg]


def test_public_url_config_accepts_https_GT_public_url_config():
    """GT-public-url-config: https:// 포함 PUBLIC_URL은 유효하게 설정됨."""
    from arachne.config import Settings

    s = Settings(PUBLIC_URL="https://example.com")  # type: ignore[call-arg]
    assert s.PUBLIC_URL == "https://example.com"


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


# ---------------------------------------------------------------------------
# GT-tunnel-timeout: asyncio.wait_for 타임아웃 시 tunnel_mode=timeout 단언
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_tunnel_manager_timeout_GT_tunnel_timeout():
    """GT-tunnel-timeout: asyncio.wait_for 타임아웃 시 tunnel_mode=timeout 단언 (subprocess mock)"""
    mock_stdout = AsyncMock()
    async def infinite_readline():
        await asyncio.sleep(100)
        return b""
    mock_stdout.readline = infinite_readline

    mock_proc = MagicMock()
    mock_proc.stdout = mock_stdout
    mock_proc.send_signal = MagicMock()
    mock_proc.wait = AsyncMock(return_value=0)

    class MockState:
        def __init__(self):
            self.base_url = None
            self.tunnel_mode = "pending"

    state = MockState()

    with patch("shutil.which", return_value="/usr/bin/cloudflared"), \
         patch("asyncio.create_subprocess_exec", return_value=mock_proc):
        manager = TunnelManager()
        await manager.start_background(state, port=8000, wait_secs=1)

    assert state.tunnel_mode == "timeout"
    assert state.base_url is None


# ---------------------------------------------------------------------------
# GT-url-validation: 스킴 없는 PUBLIC_URL=example.com → ValidationError 단언
# ---------------------------------------------------------------------------

def test_url_validation_no_scheme_GT_url_validation():
    """GT-url-validation: 스킴 없는 PUBLIC_URL=example.com → ValidationError 단언."""
    from pydantic import ValidationError
    from arachne.config import Settings

    with pytest.raises(ValidationError):
        Settings(PUBLIC_URL="example.com")  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
# GT-tunnel-cleanup: stop() 호출 시 SIGTERM 전송 단언
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_tunnel_manager_stop_terminates_process_GT_tunnel_cleanup():
    """GT-tunnel-cleanup: stop() 호출 시 SIGTERM 전송 단언."""
    import signal as _signal

    mock_proc = MagicMock()
    mock_proc.send_signal = MagicMock()
    mock_proc.wait = AsyncMock(return_value=0)

    manager = TunnelManager()
    manager._proc = mock_proc  # type: ignore[assignment]

    await manager.stop()

    mock_proc.send_signal.assert_called_once_with(_signal.SIGTERM)
    assert manager._proc is None


# ---------------------------------------------------------------------------
# GT-tunnel-nonblocking: 모드 3 기동 시(터널 pending) /health 200 즉시 반환 단언
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# GT-loader-baseurl: app.state.base_url 설정 시 loader.js에 해당 origin 포함 단언
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# GT-tunnel-webui: 관리 WebUI HTML에 #tunnelStatus 요소 및 배지 매핑 존재 단언
# ---------------------------------------------------------------------------

def test_admin_ui_contains_tunnel_status_element_GT_tunnel_webui():
    """GT-tunnel-webui: 관리 WebUI HTML에 #tunnelStatus 요소 존재 단언."""
    from fastapi.testclient import TestClient
    from arachne.main import app
    from arachne.config import settings
    settings.DISABLE_TUNNEL = True
    with TestClient(app) as client:
        resp = client.get("/ui")
    assert resp.status_code == 200
    assert 'id="tunnelStatus"' in resp.text
    assert 'pending:' in resp.text
    assert 'connected:' in resp.text
    assert 'static:' in resp.text
    assert 'disabled:' in resp.text
    assert 'missing:' in resp.text
    assert 'timeout:' in resp.text
