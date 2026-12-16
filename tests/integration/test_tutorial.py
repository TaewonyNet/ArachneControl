"""GT-tutorial: 튜토리얼 샘플 상점을 Arachne 서버가 직접 제공한다(별도 서버 불필요)."""
from fastapi.testclient import TestClient

from arachne.main import app


def test_tutorial_shop_served_publicly_GT_tutorial() -> None:
    """GT-tutorial: 인증 없이 열리고(대상 사이트 역할), 외부 리소스를 부르지 않는다."""
    with TestClient(app) as client:
        r = client.get("/tutorial/shop.html")
    assert r.status_code == 200
    assert "거미줄 문구점" in r.text
    assert 'id="more"' in r.text
    assert "http://" not in r.text and "https://" not in r.text  # 외부 리소스 없음


def test_admin_ui_defaults_to_sample_shop_GT_tutorial() -> None:
    """GT-tutorial: 교정 화면은 주소가 비면 샘플 상점(다른 호스트명)을 연다."""
    with TestClient(app) as client:
        html = client.get("/ui").text + client.get("/ui/app.js").text
    assert "function sampleShopUrl()" in html
    assert "/tutorial/shop.html" in html


def test_tutorial_item_detail_pages_GT_tutorial() -> None:
    """GT-tutorial: 상점의 상품 링크(item/<id>)가 실제 상세 페이지다(iframe 목록→상세 연습용). 없는 번호는 404."""
    with TestClient(app) as client:
        r = client.get("/tutorial/item/3")
        assert r.status_code == 200
        assert '<h1 class="title">육각 연필 12본</h1>' in r.text
        assert "4,200원" in r.text
        assert "http://" not in r.text and "https://" not in r.text
        assert client.get("/tutorial/item/10").status_code == 200
        assert client.get("/tutorial/item/0").status_code == 404
        assert client.get("/tutorial/item/11").status_code == 404
