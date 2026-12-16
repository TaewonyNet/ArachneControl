"""튜토리얼 샘플 페이지 — `GET /tutorial/shop.html`, `GET /tutorial/item/{id}` (공개, 데이터 없음).

가짜 상품 10개(처음 5개 + '더보기'로 5개)가 있는 정적 페이지와, 상품 링크가 가리키는 상세 페이지.
별도 서버 없이 Arachne 만으로 튜토리얼(목록→상세 iframe 순회 포함)을 따라 할 수 있게 한다. 관리 화면을
`127.0.0.1` 로 열고 이 페이지를 `localhost` 로 열면 브라우저 입장에서 서로 다른 사이트(출처)라 실제
수집 대상과 같은 조건이 된다(docs/tutorial).
"""
import html
import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse

router = APIRouter()

_SHOP_PATH = Path(__file__).resolve().parents[2] / "tutorial" / "shop.html"
_NO_STORE = {"Cache-Control": "no-store"}


@lru_cache(maxsize=1)
def _products() -> list[tuple[str, int, str]]:
    """shop.html 의 `const ALL = [...]` 배열을 그대로 읽는다 — 상품 데이터의 출처는 그 파일 하나."""
    text = _SHOP_PATH.read_text(encoding="utf-8")
    start = text.index("const ALL = ") + len("const ALL = ")
    end = text.index("];", start) + 1
    return [(str(n), int(p), str(t)) for n, p, t in json.loads(text[start:end])]


@router.get("/tutorial/shop.html", response_class=HTMLResponse)
async def tutorial_shop() -> HTMLResponse:
    """GET /tutorial/shop.html — 튜토리얼용 가짜 상점(외부 리소스 없음, 지어낸 데이터)."""
    return HTMLResponse(_SHOP_PATH.read_text(encoding="utf-8"), headers=_NO_STORE)


@router.get("/tutorial/item/{item_id}", response_class=HTMLResponse)
async def tutorial_item(item_id: int) -> HTMLResponse:
    """GET /tutorial/item/{id} — 상품 상세(iframe 추출·순회 연습용). 없는 번호는 404."""
    items = _products()
    if not 1 <= item_id <= len(items):
        raise HTTPException(status_code=404, detail="Not Found")
    name, price, tag = items[item_id - 1]
    n = html.escape(name)
    body = (
        "<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{n} — 거미줄 문구점</title>"
        "<style>body{margin:0;font:15px/1.5 system-ui,sans-serif;background:#f7f5f0;color:#1d1d1f}"
        "main{max-width:720px;margin:0 auto;padding:24px 16px}h1{font-size:22px;margin:0 0 8px}"
        ".price{color:#2f6f4f;font-size:18px}.tag{color:#6b6b70;font-size:13px}</style></head><body><main>"
        "<p><a href=\"../shop.html\">← 목록으로</a></p>"
        f"<h1 class=\"title\">{n}</h1>"
        f"<p class=\"price\">{price:,}원</p>"
        + (f"<p class=\"tag\">{html.escape(tag)}</p>" if tag else "")
        + f"<p class=\"desc\">상품 번호 {item_id} · 튜토리얼용으로 지어낸 상품입니다.</p>"
        "</main></body></html>"
    )
    return HTMLResponse(body, headers=_NO_STORE)
