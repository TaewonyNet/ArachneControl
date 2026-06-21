"""GT-ui-token: WebUI ADMIN_TOKEN localStorage 영속 (외부 노출 시 1회 입력).

게이트 의도(specs/17 §6): 컨트롤러(WebUI)는 ADMIN_TOKEN을 매 요청/매 URL로 다시 받지
않는다. URL `?token=`로 1회 전달되면 localStorage에 저장하고, 이후 URL에 토큰이 없어도
복원해 모든 admin 호출에 자동 첨부(`withTok`)한다. 토큰은 컨트롤러에만 있고 북마크릿엔
넣지 않는다(타겟 사이트 노출 방지) — 본 테스트는 그 "1회→영속→복원" 동작을 검증한다.

실브라우저 필요(localStorage는 JS 런타임 상태) → Playwright. live 불필요(로컬 자족).
"""
from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator

import httpx
import pytest
import uvicorn

from arachne.config import settings

_TOKEN = "s3cret-admin-xyz"
_KEY = "arachne_admin_token"  # localStorage 키(스펙 고정)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_http(url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if httpx.get(url, timeout=1.0).status_code == 200:
                return
        except Exception:
            pass
        time.sleep(0.1)
    raise TimeoutError(f"서버 미기동: {url}")


@pytest.fixture(scope="module")
def admin_base(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """ADMIN_TOKEN이 설정된(=인증 강제) 앱을 uvicorn 스레드로 기동. base_url 반환."""
    prev_token = settings.ADMIN_TOKEN
    prev_origins = settings.ALLOW_ORIGINS
    prev_db = settings.DB_URL
    prev_disable = settings.DISABLE_AUTH
    settings.DISABLE_AUTH = False  # 이 테스트는 인증 ON을 검증(세션 기본 비활성 위로 덮음)
    settings.ADMIN_TOKEN = _TOKEN
    settings.ALLOW_ORIGINS = ["*"]
    settings.DB_URL = f"sqlite:///{tmp_path_factory.mktemp('uitok') / 'uitok.db'}"
    from arachne.main import app

    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        _wait_http(f"{base}/health")
        yield base
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        settings.ADMIN_TOKEN = prev_token
        settings.ALLOW_ORIGINS = prev_origins
        settings.DB_URL = prev_db
        settings.DISABLE_AUTH = prev_disable


def test_admin_guard_active_without_token(admin_base: str) -> None:
    """전제 검증: 토큰 미동봉 admin 호출은 401(가드가 실제로 켜져 있다)."""
    r = httpx.get(f"{admin_base}/agent/operators", timeout=5.0)
    assert r.status_code == 401, f"가드 미작동(기대 401, 실제 {r.status_code})"


def test_ui_token_persisted_and_restored_GT_ui_token(admin_base: str, browser_page) -> None:
    """GT-ui-token: URL 토큰 1회 → localStorage 저장 → URL 없이 재방문 시 복원·자동 첨부."""
    with browser_page() as page:
        # 1) URL로 토큰 1회 전달 → localStorage에 영속되어야 한다
        page.goto(f"{admin_base}/ui?token={_TOKEN}", wait_until="domcontentloaded")
        page.wait_for_timeout(400)
        stored = page.evaluate(f"() => localStorage.getItem({_KEY!r})")
        assert stored == _TOKEN, f"URL 토큰이 localStorage에 미저장(={stored!r})"

        # 2) URL에 토큰 없이 재방문 → 저장본 복원되어 admin 호출이 200 (withTok 자동 첨부)
        page.goto(f"{admin_base}/ui", wait_until="domcontentloaded")
        page.wait_for_timeout(400)
        status_ok = page.evaluate(
            "async () => (await fetch(withTok('/agent/operators'))).status"
        )
        assert status_ok == 200, f"복원 실패 — admin 호출 {status_ok} (기대 200)"

        # 3) 저장본 제거 후 재방문 → 토큰 없음 → admin 호출 401 (영속이 유일 출처임을 증명)
        page.evaluate(f"() => localStorage.removeItem({_KEY!r})")
        page.goto(f"{admin_base}/ui", wait_until="domcontentloaded")
        page.wait_for_timeout(300)
        status_no = page.evaluate(
            "async () => (await fetch(withTok('/agent/operators'))).status"
        )
        assert status_no == 401, f"토큰 제거 후에도 통과({status_no}) — 영속 출처가 아님"


def test_ui_token_stripped_from_url_GT_ui_token(admin_base: str, browser_page) -> None:
    """GT-ui-token: URL `?token=`로 진입해도 저장 후 주소(URL)엔 토큰이 남지 않아야 한다.

    주소창·브라우저 히스토리·터널/프록시 access log로의 토큰 유출 방지(replaceState).
    """
    with browser_page() as page:
        page.goto(f"{admin_base}/ui?token={_TOKEN}", wait_until="domcontentloaded")
        page.wait_for_timeout(400)
        # 저장은 됐지만(=다음 단언) URL엔 토큰이 제거돼야 한다
        assert "token=" not in page.url, f"URL에 토큰 잔존(유출): {page.url}"
        assert page.evaluate(f"() => localStorage.getItem({_KEY!r})") == _TOKEN, "저장 자체는 돼야"


def test_ui_token_save_clear_buttons_GT_ui_token(admin_base: str, browser_page) -> None:
    """GT-ui-token: 실제 입력 UX — `#token-input`+[저장] 1회로 영속, [비우기]로 해제.

    URL 경로가 아닌 사람이 헤더에서 직접 입력하는 핵심 흐름을 검증한다.
    """
    with browser_page() as page:
        # 토큰 없는 상태로 진입(저장본 제거 후 재로드)
        page.goto(f"{admin_base}/ui", wait_until="domcontentloaded")
        page.evaluate(f"() => localStorage.removeItem({_KEY!r})")
        page.reload(wait_until="domcontentloaded")
        page.wait_for_timeout(300)

        # 1) 입력칸에 토큰 입력 → [저장] → localStorage 영속
        page.fill("#token-input", _TOKEN)
        page.click('button[onclick="saveTokenUi()"]')
        page.wait_for_timeout(300)
        assert page.evaluate(f"() => localStorage.getItem({_KEY!r})") == _TOKEN, "저장 버튼 미영속"

        # 2) 재방문 → 복원되어 admin 200
        page.goto(f"{admin_base}/ui", wait_until="domcontentloaded")
        page.wait_for_timeout(400)
        status_ok = page.evaluate("async () => (await fetch(withTok('/agent/operators'))).status")
        assert status_ok == 200, f"저장 토큰 복원 실패 — admin {status_ok}"

        # 3) [비우기] → 저장본 삭제 + 현 세션 토큰 해제 → admin 401
        page.click('button[onclick="clearTokenUi()"]')
        page.wait_for_timeout(300)
        assert page.evaluate(f"() => localStorage.getItem({_KEY!r})") is None, "비우기 미삭제"
        status_no = page.evaluate("async () => (await fetch(withTok('/agent/operators'))).status")
        assert status_no == 401, f"비우기 후에도 통과({status_no})"
