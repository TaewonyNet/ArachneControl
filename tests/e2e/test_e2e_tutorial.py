"""GT-tutorial-run: docs/tutorial/README.md 1·2부를 사람이 하는 순서 그대로 실제 화면으로 따라간다.

관리 화면(127.0.0.1)과 샘플 상점(localhost)을 헤드리스 크롬 탭 두 개로 열고, 문서에 적힌 버튼·칸만
눌러서 문서가 약속한 결과(1부: 보이는 5개 자동 저장, 2부: 더보기 뒤 10개 추출·레시피 저장)를 확인한다.
문서의 버튼 이름이나 흐름이 화면과 어긋나면 여기서 깨진다. 3부(MCP)는 GT-mcp-server 가 같은 상점으로 본다.

문서 그림 다시 찍기(같은 이름으로 덮어씀):
    ARACHNE_TUTORIAL_SHOTS=docs/tutorial/img uv run pytest tests/e2e/test_e2e_tutorial.py
"""
from __future__ import annotations

import os
import re
import time
import urllib.parse
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from conftest import read_collections

SHOTS = os.environ.get("ARACHNE_TUTORIAL_SHOTS", "")
FIRST_FIVE = ["거미줄 노트 A5", "실크 젤펜 0.38", "육각 연필 12본", "투명 자 30cm", "마스킹테이프 세트"]
ALL_TEN = FIRST_FIVE + ["크라프트 봉투 10매", "미니 스테이플러", "형광펜 5색", "포스트잇 대용량", "가죽 필통"]


def shot(page: Any, name: str, full: bool = False) -> None:
    """ARACHNE_TUTORIAL_SHOTS 가 있으면 문서 그림을 찍는다(없으면 아무것도 안 함)."""
    if SHOTS:
        page.screenshot(path=str(Path(SHOTS) / name), full_page=full)


def click_bookmarklet(page: Any, href: str) -> None:
    """북마크바의 북마크릿을 누른 것과 같다 — javascript: 본문을 그 페이지에서 실행."""
    assert href.startswith("javascript:")
    page.evaluate(urllib.parse.unquote(href[len("javascript:"):]))


def until(cond: Callable[[], Any], timeout: float = 15.0, step: float = 0.3,
          why: Callable[[], Any] | None = None) -> Any:
    """cond() 가 참이 될 때까지 기다려 그 값을 돌려준다. 시간 안에 안 되면 why() 를 붙여 실패."""
    deadline = time.monotonic() + timeout
    while True:
        v = cond()
        if v:
            return v
        if time.monotonic() > deadline:
            pytest.fail(f"{timeout}s 안에 조건이 안 맞음" + (f": {why()}" if why else ""))
        time.sleep(step)


@pytest.fixture()
def tabs(api_base: str) -> Iterator[tuple[Any, Any, str]]:
    """(브라우저 컨텍스트, 관리 화면 탭, 상점 주소). 관리 화면은 127.0.0.1, 상점은 localhost(다른 사이트)."""
    from playwright.sync_api import sync_playwright

    shop_url = api_base.replace("127.0.0.1", "localhost") + "/tutorial/shop.html"
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        ctx = browser.new_context(viewport={"width": 1280, "height": 900}, locale="ko-KR")
        ui = ctx.new_page()
        ui.goto(f"{api_base}/ui", wait_until="load")
        try:
            yield ctx, ui, shop_url
        finally:
            browser.close()


def make_bookmarklet(ui: Any, label: str) -> tuple[str, str]:
    """1-1. 북마크릿 탭 → 라벨 → 생성. (op, 북마크릿 href)."""
    ui.click("#nav-bm")
    ui.fill("#opLabel", label)
    ui.click('button[onclick="makeOp()"]')
    ui.wait_for_selector("#opResult a.bm")
    href = ui.get_attribute("#opResult a.bm", "href")
    assert "🕷" in ui.inner_text("#opResult a.bm")
    m = re.search(r"op=(op_[a-f0-9]+)", urllib.parse.unquote(href))
    assert m, "북마크릿에 op 가 없음"
    return m.group(1), href


def text_values(row: dict) -> list[str]:
    items = (row.get("payload") or {}).get("items") or []
    return [i["value"] for i in items if i.get("field") == "text"]


def test_tutorial_part1_site_registration_GT_tutorial_run(tabs, db_path: str) -> None:
    """GT-tutorial-run 1부: 사이트 등록 → 상점에서 북마크릿 → 보이는 5개가 데이터 탭에 저장."""
    ctx, ui, shop_url = tabs
    shot(ui, "01-home.png")

    op, href = make_bookmarklet(ui, "튜토리얼")
    shot(ui, "02-bookmarklet.png")

    # 1-2. 사이트 탭: localhost / .product .name / text,href → 저장
    ui.click("#nav-site")
    ui.fill("#tHost", "localhost")
    ui.fill("#tSel", ".product .name")
    ui.fill("#tFields", "text,href")
    ui.click('button[onclick="addTarget()"]')
    until(lambda: "localhost" in ui.inner_text("body"))
    shot(ui, "03-site.png")

    # 1-3. 상점에서 북마크릿 클릭 — 화면 변화 없이 조용히 수집
    shop = ctx.new_page()
    shop.goto(shop_url, wait_until="load")
    click_bookmarklet(shop, href)
    rows = until(lambda: [r for r in read_collections(db_path, op) if text_values(r)], timeout=20)
    shot(shop, "04-shop-after-bookmarklet.png")

    # 1-4. 데이터: 상품 5개 × (text, href)
    assert text_values(rows[0]) == FIRST_FIVE
    assert len(rows[0]["payload"]["items"]) == 10
    ui.bring_to_front()
    ui.click("#nav-data")
    until(lambda: "5개 · text, href" in ui.inner_text("#cTable"))
    ui.click("#cTable details summary")
    assert "거미줄 노트 A5" in ui.inner_text("#cTable table.recs")
    shot(ui, "05-data.png")

    # 1-5. CSV 내려받기 — 상품 하나 = 한 줄(엑셀용 BOM)
    ui.fill("#cTarget", "localhost")
    with ui.expect_download() as dl:
        ui.click("#exportCsv")
    lines = Path(dl.value.path()).read_bytes().decode("utf-8-sig").splitlines()
    assert lines[0] == "received_at,target,source,text,href"
    assert [ln.split(",")[3] for ln in lines[1:]] == FIRST_FIVE


def test_tutorial_part2_calibration_recipe_GT_tutorial_run(tabs, db_path: str) -> None:
    """GT-tutorial-run 2부: 교정 연결 → 프리셋 → 🎯 픽 2번 → 전체 재생 10개(데이터 탭에도 저장) → 레시피 저장."""
    ctx, ui, _shop_url = tabs
    op, _href = make_bookmarklet(ui, "튜토리얼2")

    # 2-1. 운영중 북마크릿의 교정 → 주소 비운 채 새 탭에서 열기 → 연결 안내 → 북마크릿 → 🟢
    ui.click("#opTable button.btn")
    ui.wait_for_selector("#calibConn")
    assert ui.input_value("#calibUrl") == ""
    assert ui.is_visible("#connectGuide"), "연결 전에 안내가 보여야 함"
    assert ui.locator("#guideBm a.bm").count() >= 1, "안내에 이 북마크릿 버튼이 있어야 함"
    shot(ui, "06-connect-guide.png")
    with ctx.expect_page() as newp:
        ui.click('button[onclick="openTargetWindow()"]')
    shop = newp.value
    shop.wait_for_load_state("load")
    assert shop.url.startswith("http://localhost:") and shop.url.endswith("/tutorial/shop.html")
    click_bookmarklet(shop, ui.get_attribute("#guideBm a.bm", "href"))
    until(lambda: "🟢" in ui.inner_text("#calibConn"), timeout=20)
    until(lambda: not ui.is_visible("#connectGuide"))

    # 2-2. 빠른 시작: 더보기 클릭 후 추출 → click / wait / extract
    ui.click('button[onclick="addPreset(1)"]')
    steps = ui.evaluate("_steps.map(s => s.action)")
    assert steps == ["click", "wait", "extract"]

    # 2-3. 🎯 픽으로 빈칸 채우기
    def pick(step: int, target: str, shot_name: str | None = None) -> str:
        ui.click(f'button[onclick="editStep({step})"]')
        ui.click(f'.edit-panel-row[data-editing="{step}"] .pickfield-btn')
        shop.wait_for_selector("#__arachne_banner", state="visible", timeout=10000)  # 픽 모드 파란 띠
        if shot_name:
            shot(shop, shot_name)
        shop.click(target)
        field = f'.edit-panel-row[data-editing="{step}"] input'
        return until(lambda: ui.input_value(field), timeout=15)

    assert pick(0, "#more", "07-pick-mode.png") == "#more"
    shot(ui, "08-picked.png")
    ui.click('button[onclick="saveEdit(0)"]')
    assert pick(2, ".product:nth-child(2) .name") == "a.name"
    ui.click('button[onclick="saveEdit(2)"]')
    assert shop.evaluate("document.querySelectorAll('.product').length") == 5, "픽 클릭이 실제로 눌리면 안 됨"

    # 2-4. 전체 재생 → 상점에 10개 + 초록 테두리, 결과 count 10
    ui.click('button[onclick="replayAll()"]')
    # 재생의 extract 결과는 "[extract] {...}" — 픽할 때의 미리보기(앞에 [..] 없음)와 구분한다.
    meta = until(lambda: (m := ui.inner_text("#calibResMeta")).startswith("[extract]") and m, timeout=30,
                 why=lambda: (ui.inner_text("#replayMsg"), ui.inner_text("#calibResMeta")[:200],
                              ui.inner_text("#calibConn")))
    assert '"count":10' in meta
    assert shop.evaluate("document.querySelectorAll('.product').length") == 10
    outlined = shop.evaluate("Array.from(document.querySelectorAll('a.name')).filter(e => e.style.outline).length")
    assert outlined == 10
    page_text = ui.inner_text("#calibResTable")
    for name in ALL_TEN:
        assert name in page_text
    # 재생으로 모은 10개는 데이터 탭(DB)에도 저장된다
    saved = until(lambda: [r for r in read_collections(db_path, op) if len(text_values(r)) == 10])
    assert text_values(saved[0]) == ALL_TEN and saved[0]["target"] == "localhost"
    shot(ui, "09-replay.png", full=True)
    shot(shop, "10-shop-highlight.png", full=True)

    # 2-5. 레시피 저장
    ui.fill("#recName", "문구점 전체 상품")
    ui.fill("#recHost", "localhost")
    ui.click('button[onclick="saveRecipe()"]')
    until(lambda: ui.inner_text("#recMsg").strip())
    assert "저장" in ui.inner_text("#recMsg")
    shot(ui, "11-recipe-saved.png")
