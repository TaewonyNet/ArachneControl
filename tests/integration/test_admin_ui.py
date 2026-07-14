"""WebUI 백엔드 통합 테스트 — GT-admin.

북마크릿 생성 · 사이트 등록 · 데이터 확인 · 로그 확인 4기능의 API를 가린다.
"""
import asyncio
import os

import pytest
from fastapi.testclient import TestClient

from arachne.adapters.store.db import init_db
from arachne.config import settings
from arachne.main import app


@pytest.fixture(scope="module", autouse=True)
def setup_admin_db():
    db_path = "test_admin_ui.db"
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)
    settings.DB_URL = f"sqlite:///{db_path}"
    settings.TARGETS = {}
    asyncio.run(init_db(settings.DB_URL))
    yield
    for suffix in ("", "-wal", "-shm"):
        p = db_path + suffix
        if os.path.exists(p):
            os.remove(p)


def test_ui_page_served_GT_admin():
    """GT-admin: GET /ui → 탭(현황·북마크릿·사이트·데이터·로그) HTML 페이지."""
    with TestClient(app) as client:
        r = client.get("/ui")
        assert r.status_code == 200
        assert "text/html" in r.headers["content-type"]
        body = r.text
        for tab in ("현황", "북마크릿", "교정", "사이트", "데이터", "로그"):
            assert tab in body, f"UI 탭 누락: {tab}"
        # 탭 전환 스크립트 + 운영중 북마크릿 목록 + 액션 타임라인 교정 콘솔 존재
        assert "showTab(" in body and "운영중인 북마크릿" in body
        assert "라이브 교정" in body and "openCalib(" in body
        assert "액션 타임라인" in body and "전체 재생" in body and "레시피 저장" in body
        # UX 1차 개선 요소: 동적 폼·친절 라벨·토스트·빈상태 CTA
        assert "목록 가져오기" in body, "친절한 동작 라벨 누락"
        assert 'id="toast"' in body and "showToast(" in body, "에러 토스트 누락"
        assert 'id="homeCta"' in body, "빈상태 CTA 영역 누락"
        # UX 2차 표준화(클릭 이동 입력 검토 반영): 액션별 스키마 단일 소스 + 인라인 편집·
        # 드래그 재정렬·프리셋·픽 후 자동 포커스 복귀.
        assert "const ACTION_SCHEMA = {" in body, "표준화된 액션 스키마 누락"
        assert "renderActionFields(" in body and "renderOneField(" in body, "동적 필드 렌더러 누락"
        assert "onRowDragStart(" in body and "onRowDrop(" in body, "드래그 재정렬 누락"
        assert "addPreset(" in body, "빠른 시작 프리셋 누락"
        assert "armPickFor(" in body and "focusTargetWindow(" in body, "픽 타겟팅/대상창 포커스 누락"


def test_list_operators_GT_admin():
    """GT-admin: GET /agent/operators → 운영중 북마크릿 목록(각자 북마크릿 코드 포함)."""
    with TestClient(app) as client:
        made = client.post("/agent/operators", json={"label": "list-op"}).json()
        lst = client.get("/agent/operators").json()
        ops = {o["op_id"]: o for o in lst["operators"]}
        assert made["op_id"] in ops, "발급한 op가 목록에 없음"
        row = ops[made["op_id"]]
        assert "/agent/loader.v2.js?op=" in row["bookmarklet"]
        assert "collection_count" in row


def test_delete_target_GT_admin():
    """GT-admin: 사이트 수정(삭제) — 등록 해제 후 목록·commands.js 반영."""
    with TestClient(app) as client:
        client.post("/agent/targets", json={
            "host": "del-site.example.com", "selector": "h1", "fields": ["text"],
        })
        d = client.delete("/agent/targets/del-site.example.com").json()
        assert d["removed"] is True
        hosts = [t["host"] for t in client.get("/agent/targets").json()["targets"]]
        assert "del-site.example.com" not in hosts
        # 삭제 후 커맨드 발행 없음(빈 프로그램)
        cmds = client.get("/agent/commands.js?op=op_x&target=del-site.example.com").text
        assert "_aaq.push(" not in cmds


def test_ui_js_syntax_valid_GT_admin():
    """GT-admin: /ui의 인라인 JS가 문법 유효(node --check). 인라인 문자열 JS 오류 적발.

    (게이트가 JS를 실행하지 않는 맹점 보강 — node 있으면 강제, 없으면 skip.)
    """
    import re
    import shutil
    import subprocess
    import tempfile

    from arachne.api.v1.admin import _UI_HTML

    node = shutil.which("node")
    if not node:
        pytest.skip("node 미설치 — JS 구문검사 건너뜀")
    m = re.search(r"<script>(.*)</script>", _UI_HTML, re.S)
    assert m, "UI에 <script> 없음"
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(m.group(1))
        path = f.name
    r = subprocess.run([node, "--check", path], capture_output=True, text=True)
    assert r.returncode == 0, f"UI JS 문법 오류:\n{r.stderr}"


def test_bookmarklet_uses_v2_loader_GT_admin():
    """GT-admin: 북마크릿 생성 → loader.v2.js 를 로드(불변 인터프리터)."""
    with TestClient(app) as client:
        r = client.post("/agent/operators", json={"label": "ui"})
        assert r.status_code == 200
        data = r.json()
        assert data["op_id"].startswith("op_")
        assert "/agent/loader.v2.js?op=" in data["bookmarklet"], "북마크릿이 v2 로더를 안 씀"


def test_target_register_and_list_GT_admin():
    """GT-admin: 사이트 등록 → 목록 반영 + commands.js 즉시 발행."""
    with TestClient(app) as client:
        reg = client.post("/agent/targets", json={
            "host": "ui-site.example.com",
            "selector": "h1.title",
            "fields": ["text", "href"],
        })
        assert reg.status_code == 200
        assert reg.json()["host"] == "ui-site.example.com"

        lst = client.get("/agent/targets").json()
        hosts = [t["host"] for t in lst["targets"]]
        assert "ui-site.example.com" in hosts

        # 등록한 타깃이 commands.js 발행에 즉시 반영(런타임 등록 우선)
        cmds = client.get("/agent/commands.js?op=op_x&target=ui-site.example.com").text
        assert '"collect"' in cmds and "h1.title" in cmds


def test_collections_list_GT_admin():
    """GT-admin: 데이터 확인 — 적재 후 /api/v1/collections 목록 노출."""
    with TestClient(app) as client:
        op = "op_admin_data"
        put = client.put("/api/v1/collect", json={
            "task_id": "t_admin_1", "stage": "script", "target": "ui-site.example.com",
            "collected_at": "2026-06-04T00:00:00+00:00",
            "payload": {"items": [{"field": "text", "value": "데이터"}]},
            "client_meta": {"url": "https://ui-site.example.com/", "ua": "t"},
            "op_id": op, "client_id": "c_admin", "sig": None,
        })
        assert put.status_code == 202

        res = client.get(f"/api/v1/collections?op={op}").json()
        assert res["count"] >= 1
        row = res["collections"][0]
        assert row["target"] == "ui-site.example.com"
        assert row["op_id"] == op
        assert row["site_id"], "site_id 자동 매핑 누락"


def test_admin_token_guard_GT_admin():
    """GT-admin: ADMIN_TOKEN 설정 시 관리 API는 토큰 필요(런타임 수집 API는 개방)."""
    old = settings.ADMIN_TOKEN
    settings.ADMIN_TOKEN = "secret123"
    try:
        with TestClient(app) as client:
            # 토큰 없음 → 401 (관리 mutating 엔드포인트 전반 — 존재가 아니라 '실제 차단' 검증)
            blocked = [
                ("post", "/agent/operators", {"json": {"label": "x"}}),
                ("patch", "/agent/operators/op_x", {"json": {"label": "y"}}),
                ("delete", "/agent/operators/op_x", {}),
                ("post", "/agent/targets", {"json": {"host": "h", "selector": "s"}}),
                ("delete", "/agent/targets/h", {}),
                ("delete", "/api/v1/collections?task_id=t&stage=script", {}),
                ("post", "/admin/reprocess", {}),
                ("post", "/agent/trial?op=x", {"json": {"selector": ".a"}}),
                ("post", "/agent/action?op=x", {"json": {"action": "click", "selector": ".a"}}),
                ("post", "/agent/recipes?op=x", {"json": {"name": "n"}}),
                ("delete", "/agent/recipes/r_x", {}),
                ("get", "/agent/targets", {}),
                ("get", "/admin/logs", {}),
                ("get", "/api/v1/collections", {}),
            ]
            for method, path, kw in blocked:
                r = getattr(client, method)(path, **kw)
                assert r.status_code == 401, f"가드 누락(토큰없이 통과): {method.upper()} {path} → {r.status_code}"
            # 헤더/쿼리 토큰 → 통과
            assert client.get("/agent/targets", headers={"X-Admin-Token": "secret123"}).status_code == 200
            assert client.get("/admin/logs?token=secret123").status_code == 200
            # 런타임 수집 API는 토큰 없이도 개방(북마크릿/클라이언트용)
            assert client.get("/agent/commands.js?op=x&target=none").status_code == 200
            assert client.get("/agent/loader.v2.js").status_code == 200
            assert client.put("/api/v1/collect", json={
                "task_id": "t_open", "stage": "script", "target": "ex.com",
                "collected_at": "2026-06-07T00:00:00+00:00", "payload": {},
                "client_meta": {"url": "https://ex.com/", "ua": "t"},
                "op_id": "op_o", "client_id": "c", "sig": None}).status_code in (202, 413)
    finally:
        settings.ADMIN_TOKEN = old


def test_operator_rename_and_delete_GT_admin():
    """GT-admin: 북마크릿(operator) 라벨 수정 + 삭제(모든 항목 CRUD)."""
    with TestClient(app) as client:
        op = client.post("/agent/operators", json={"label": "old"}).json()["op_id"]
        # 수정
        r = client.patch(f"/agent/operators/{op}", json={"label": "새이름"})
        assert r.status_code == 200 and r.json()["label"] == "새이름"
        names = {o["op_id"]: o["label"] for o in client.get("/agent/operators").json()["operators"]}
        assert names.get(op) == "새이름", "라벨 수정 미반영"
        # 삭제
        d = client.delete(f"/agent/operators/{op}").json()
        assert d["removed"] is True
        assert op not in {o["op_id"] for o in client.get("/agent/operators").json()["operators"]}


def test_collection_delete_GT_admin():
    """GT-admin: 수집 데이터 1건 삭제."""
    with TestClient(app) as client:
        op = client.post("/agent/operators", json={"label": "d"}).json()["op_id"]
        client.put("/api/v1/collect", json={
            "task_id": "t_del_1", "stage": "script", "target": "ex.com",
            "collected_at": "2026-06-07T00:00:00+00:00", "payload": {"items": []},
            "client_meta": {"url": "https://ex.com/", "ua": "t"},
            "op_id": op, "client_id": "c", "sig": None})
        assert any(r["task_id"] == "t_del_1" for r in client.get(f"/api/v1/collections?op={op}").json()["collections"])
        d = client.delete("/api/v1/collections?task_id=t_del_1&stage=script").json()
        assert d["removed"] is True
        assert not any(r["task_id"] == "t_del_1" for r in client.get(f"/api/v1/collections?op={op}").json()["collections"])


def test_logs_endpoint_GT_admin():
    """GT-admin: 로그 확인 — /admin/logs 가 인메모리 로그를 반환."""
    with TestClient(app) as client:
        # health 호출이 로그를 남김
        client.get("/health")
        res = client.get("/admin/logs?limit=50").json()
        assert "logs" in res and isinstance(res["logs"], list)
        assert res["count"] >= 1, "로그 버퍼가 비어있음"
        sample = res["logs"][-1]
        assert {"time", "level", "name", "message"} <= set(sample.keys())
