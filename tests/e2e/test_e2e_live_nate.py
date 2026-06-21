"""GT-real(라이브): 실 m.nate.com 랭킹을 실브라우저로 우리 스크립트가 추출.

@pytest.mark.live — CI 기본 skip. 실행: `uv run pytest -m live`
법적 가드(specs/08): 1회 수동 트리거 · 요청 간 ≥1s · 본문 미저장(순위·제목·url만) · ToS 운영자 책임.
anti-bot이 강하면 Scrapling StealthyFetcher(camoufox)로 드라이버 교체(`scrapling install`).
"""
from __future__ import annotations

import time

import pytest

from conftest import RANK_SCRIPT


@pytest.mark.live
def test_gt_real_live_nate_ranking() -> None:
    """GT-real: 실 nate rank/list에서 RANK_SCRIPT가 진짜 랭킹 ≥10건 추출(실제 제목·/view/ url)."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"]
        )
        page = browser.new_page()
        # robots/매너: 1회 진입, 렌더 대기 1s
        page.goto("https://m.news.nate.com/rank/list",
                  wait_until="domcontentloaded", timeout=30000)
        time.sleep(1.0)
        result = page.evaluate("() => { " + RANK_SCRIPT + " }")
        browser.close()

    ranking = result["ranking"]
    assert len(ranking) >= 10, f"실 nate 랭킹 추출 실패(구조 변경?): {len(ranking)}건"
    assert all("/view/" in it["url"] for it in ranking), "기사 url(/view/) 누락"
    assert all(it["title"] for it in ranking), "빈 제목 존재"
    assert ranking[0]["rank"] >= 1
