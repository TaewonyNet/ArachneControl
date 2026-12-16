"""라이브 교정 파이프 통합 테스트 (specs/17) — GT-pipe · GT-rule.

UI가 trial 투입 → loader가 poll로 수신 → 결과 회신 → session에 반영,
교정 완료 규칙을 op에 1:1 저장 → commands.js가 op 규칙 우선 발행.
"""
import asyncio
import json
import os
from urllib.parse import quote

from fastapi.testclient import TestClient

from arachne.adapters.store.db import init_db
from arachne.config import settings
from arachne.main import app

import pytest


@pytest.fixture(scope="module", autouse=True)
def setup_calib_db():
    db_path = "test_calibrate.db"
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


def _new_op(client: TestClient) -> str:
    return client.post("/agent/operators", json={"label": "calib"}).json()["op_id"]


def test_pipe_trial_poll_result_session_GT_pipe():
    """GT-pipe: trial 투입 → poll 수신 → 결과 회신 → session 연결·결과·히스토리 반영."""
    with TestClient(app) as client:
        op = _new_op(client)

        # 1) UI가 셀렉터 시도 투입
        q = client.post(f"/agent/trial?op={op}", json={"selector": "h1.title", "fields": ["text"]})
        assert q.status_code == 200 and q.json()["queued"] is True

        # 2) loader 폴링 → 대기 명령 수신(JSONP) + 연결 표시
        poll = client.get(f"/agent/poll.js?op={op}&cb=myPoll").text
        assert poll.startswith("myPoll(")
        assert "trial-collect" in poll and "h1.title" in poll

        # 3) 폴링 직후 한 번 더 폴링하면 큐는 비어있어야(드레인)
        poll2 = client.get(f"/agent/poll.js?op={op}").text
        assert "trial-collect" not in poll2

        # 4) loader가 결과 회신(이미지 비콘)
        env = {"op": op, "host": "ex.com", "selector": "h1.title",
               "payload": {"items": [{"field": "text", "value": "제목"}]}}
        r = client.get(f"/api/v1/trial.json?envelope={quote(json.dumps(env))}")
        assert r.status_code == 202

        # 5) UI가 세션 조회 → 연결됨 + 최신 결과 + 히스토리
        s = client.get(f"/agent/session?op={op}").json()
        assert s["connected"] is True, "폴링 직후 연결로 표시돼야"
        assert s["last_result"]["payload"]["items"][0]["value"] == "제목"
        assert len(s["trials"]) >= 1, "교정 히스토리에 남아야"


def test_pick_mode_command_GT_pipe():
    """GT-pipe: 클릭-픽 모드 토글이 명령 큐로 전달된다."""
    with TestClient(app) as client:
        op = _new_op(client)
        client.post(f"/agent/pick?op={op}", json={"on": True})
        poll = client.get(f"/agent/poll.js?op={op}").text
        assert '"pick"' in poll and "true" in poll.lower()


def test_op_rule_drives_commands_GT_rule():
    """GT-rule: op에 저장된 규칙이 commands.js 발행을 1:1 주도(타깃 호스트 무관)."""
    with TestClient(app) as client:
        op = _new_op(client)
        save = client.post(f"/agent/rule?op={op}",
                           json={"host": "ex.com", "selector": ".price", "fields": ["text"]})
        assert save.status_code == 200 and save.json()["selector"] == ".price"

        # 어떤 target으로 요청해도 op 규칙이 발행됨(op 1:1)
        cmds = client.get(f"/agent/commands.js?op={op}&target=anything.else").text
        assert '"collect"' in cmds and ".price" in cmds


def test_no_rule_no_command_GT_rule():
    """GT-rule: 규칙 미저장 op + 미등록 타깃 → 빈 프로그램(발행 없음)."""
    with TestClient(app) as client:
        op = _new_op(client)
        cmds = client.get(f"/agent/commands.js?op={op}&target=unregistered.host").text
        assert "_aaq.push(" not in cmds


def test_typed_action_enqueue_and_verify_GT_action():
    """GT-action: 타입 액션 투입 → poll 수신(cmd=action) → 검증 결과 회신 → session 반영."""
    with TestClient(app) as client:
        op = _new_op(client)
        # 어드민 활성 표시(폴링 유지)
        client.get(f"/agent/session?op={op}")
        # 타입 액션(click) 투입
        q = client.post(f"/agent/action?op={op}", json={"action": "click", "selector": ".more"})
        assert q.status_code == 200 and q.json()["action"] == "click"
        # loader 폴링 → action 명령 수신
        poll = client.get(f"/agent/poll.js?op={op}").text
        assert '"cmd": "action"' in poll and ".more" in poll
        # loader가 행위 검증 회신
        env = {"op": op, "action": "click", "verify": {"found": 1, "dom_delta": 3}}
        r = client.get(f"/api/v1/action-result.json?envelope={quote(json.dumps(env))}")
        assert r.status_code == 202
        s = client.get(f"/agent/session?op={op}").json()
        assert s["last_result"]["verify"]["dom_delta"] == 3


def test_action_whitelist_rejects_script_GT_action():
    """GT-action: 비-화이트리스트(script) 액션은 422로 거부(교정 경계)."""
    with TestClient(app) as client:
        op = _new_op(client)
        r = client.post(f"/agent/action?op={op}", json={"action": "script", "code": "alert(1)"})
        assert r.status_code == 422


def test_recipes_many_per_site_GT_recipe():
    """GT-recipe: 한 사이트에 여러 레시피 저장·목록·단건(site_id 귀속)."""
    with TestClient(app) as client:
        op = _new_op(client)
        steps = [{"action": "scroll", "to": "bottom"}]
        extract = {"action": "extract", "selector": "li a", "fields": ["text", "href"]}
        a = client.post(f"/agent/recipes?op={op}", json={
            "site_id": "s_x", "name": "랭킹 목록", "steps": steps, "extract": extract}).json()
        b = client.post(f"/agent/recipes?op={op}", json={
            "site_id": "s_x", "name": "댓글 목록", "steps": steps, "extract": extract}).json()
        assert a["recipe_id"] != b["recipe_id"], "레시피는 사이트당 여러 개"

        lst = client.get("/agent/recipes?site_id=s_x").json()["recipes"]
        names = {r["name"] for r in lst}
        assert {"랭킹 목록", "댓글 목록"} <= names

        one = client.get(f"/agent/recipes/{a['recipe_id']}").json()
        assert one["name"] == "랭킹 목록" and one["extract"]["selector"] == "li a"


def test_recipe_host_and_delete_GT_recipe():
    """GT-recipe: host(적용 대상) 저장·노출 + 삭제."""
    with TestClient(app) as client:
        op = _new_op(client)
        saved = client.post(f"/agent/recipes?op={op}", json={
            "host": "ex.com", "name": "삭제대상",
            "steps": [{"action": "scroll", "to": "bottom"}],
            "extract": {"action": "extract", "selector": "li a", "fields": ["text"]}}).json()
        rid = saved["recipe_id"]
        assert saved["host"] == "ex.com"

        one = client.get(f"/agent/recipes/{rid}").json()
        assert one["host"] == "ex.com", "적용 대상 host 미저장"

        d = client.delete(f"/agent/recipes/{rid}").json()
        assert d["removed"] is True
        assert client.get(f"/agent/recipes/{rid}").status_code == 404


def test_recipe_all_action_types_roundtrip_GT_recipe():
    """GT-recipe(복합): 7종 변형 액션 전부 + 추출로 구성한 레시피 저장→재로딩 무결."""
    with TestClient(app) as client:
        op = _new_op(client)
        steps = [
            {"action": "click", "selector": ".more"},
            {"action": "hover", "selector": "#menu"},
            {"action": "scroll", "to": "bottom"},
            {"action": "scroll", "by": 800},
            {"action": "swipe", "selector": "#rail", "direction": "left", "times": 3},
            {"action": "wait", "ms": 500},
            {"action": "drag", "from_sel": ".a", "to_sel": ".b"},
        ]
        extract = {"action": "extract", "selector": 'li a[href*="/view/"]', "fields": ["text", "href"]}
        saved = client.post(f"/agent/recipes?op={op}", json={
            "host": "ex.com", "name": "복합", "steps": steps, "extract": extract}).json()

        got = client.get(f"/agent/recipes/{saved['recipe_id']}").json()
        assert got["steps"] == steps, "다단계 변형 액션이 보존돼야"
        assert got["extract"] == extract
        # 모든 단계가 화이트리스트 타입 액션으로 유효(서버 검증 통과했음을 재확인)
        assert {s["action"] for s in got["steps"]} == {"click", "hover", "scroll", "swipe", "wait", "drag"}


def test_pipe_multi_action_ordering_GT_pipe():
    """GT-pipe(복합): 여러 액션을 순서대로 투입 → 한 번의 poll에 순서 보존 드레인."""
    with TestClient(app) as client:
        op = _new_op(client)
        client.get(f"/agent/session?op={op}")  # admin 활성
        for sel in ("#a", "#b", "#c"):
            client.post(f"/agent/action?op={op}", json={"action": "click", "selector": sel})
        poll = client.get(f"/agent/poll.js?op={op}").text
        # 순서 보존: a → b → c
        ia, ib, ic = poll.find('"#a"'), poll.find('"#b"'), poll.find('"#c"')
        assert -1 < ia < ib < ic, f"액션 순서가 보존돼야. poll={poll[:120]}"
        # 드레인 후 빈 큐
        assert "#a" not in client.get(f"/agent/poll.js?op={op}").text


def test_recipe_rejects_bad_step_GT_recipe():
    """GT-recipe: 레시피 단계에 비-화이트리스트 액션이 있으면 422."""
    with TestClient(app) as client:
        op = _new_op(client)
        r = client.post(f"/agent/recipes?op={op}", json={
            "site_id": "s_x", "name": "나쁨", "steps": [{"action": "script", "code": "x"}]})
        assert r.status_code == 422


def test_mobile_request_size_validated_GT_mobile_handoff():
    """GT-mobile-handoff: 모바일 창 크기는 휴대폰~태블릿 범위만(422). 창 넘김 자체는 e2e."""
    with TestClient(app) as client:
        op = _new_op(client)
        assert client.post(f"/agent/mobile?op={op}", json={"width": 10, "height": 844}).status_code == 422
        assert client.post(f"/agent/mobile?op={op}", json={"width": 390, "height": 844}).status_code == 200


def _result(client: TestClient, env: dict) -> None:
    assert client.get("/api/v1/action-result.json?envelope=" + quote(json.dumps(env))).status_code == 202


def test_extract_result_saved_to_collections_GT_action():
    """GT-action: 탭이 회신한 extract 결과(교정 재생·MCP)는 데이터 탭(collections)에 사이트 등록 수집과
    같은 형태로 저장된다. 검증용 액션(click 등)이나 페이지 주소가 없는 회신은 저장하지 않는다."""
    with TestClient(app) as client:
        op = _new_op(client)
        items = [{"field": "text", "value": "가죽 필통"}, {"field": "href", "value": "http://shop.test/item/10"}]
        _result(client, {"op": op, "action": "extract", "u": "http://shop.test/list", "cid": "c_tab1",
                         "verify": {"count": 1, "items": 2, "sample": items}})
        _result(client, {"op": op, "action": "click", "u": "http://shop.test/list", "cid": "c_tab1",
                         "verify": {"found": 1, "dom_delta": 3}})
        _result(client, {"op": op, "action": "extract", "cid": "c_tab1",
                         "verify": {"count": 1, "items": 2, "sample": items}})   # 주소 없음

        rows = client.get(f"/api/v1/collections?op={op}").json()["collections"]
        assert len(rows) == 1
        row = rows[0]
        assert row["target"] == "shop.test" and row["status"] == "stored"
        assert row["payload"]["items"] == items
        assert row["payload"]["source"] == "extract"
        # 교정 화면의 "최신 검증/추출"은 그대로
        assert client.get(f"/agent/session?op={op}").json()["last_result"]["action"] == "extract"


def test_export_collections_csv_and_json_GT_export():
    """GT-export: 저장된 수집을 상품 하나 = 한 줄로 내려받는다(CSV·JSON), 사이트·op 로 거른다."""
    with TestClient(app) as client:
        op = _new_op(client)
        items = [{"field": "text", "value": "노트"}, {"field": "href", "value": "http://exp.test/1"},
                 {"field": "text", "value": "=SUM(A1)"}, {"field": "href", "value": "http://exp.test/2"}]
        _result(client, {"op": op, "action": "extract", "u": "http://exp.test/list", "cid": "c_tab1",
                         "verify": {"count": 2, "items": 4, "sample": items}})
        _result(client, {"op": op, "action": "extract", "u": "http://other.test/", "cid": "c_tab1",
                         "verify": {"count": 1, "items": 1, "sample": [{"field": "text", "value": "딴곳"}]}})

        r = client.get(f"/api/v1/collections/export?format=csv&op={op}&target=exp.test")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        assert "attachment" in r.headers["content-disposition"]
        lines = r.content.decode("utf-8-sig").splitlines()
        assert lines[0] == "received_at,target,source,text,href"
        assert [ln.split(",", 2)[2] for ln in lines[1:]] == [
            "extract,노트,http://exp.test/1", "extract,'=SUM(A1),http://exp.test/2"]

        j = client.get(f"/api/v1/collections/export?format=json&op={op}").json()
        assert {row["target"] for row in j["rows"]} == {"exp.test", "other.test"} and len(j["rows"]) == 3
        assert client.get(f"/api/v1/collections?op={op}&target=other.test").json()["count"] == 1


def test_replay_enqueues_all_steps_atomically_GT_recipe():
    """GT-recipe: 전체 재생은 서버가 단계를 전부 검증한 뒤 한 번에 넣는다(UI·MCP 같은 함수).
    틀린 단계가 하나라도 있으면 아무것도 넣지 않는다."""
    with TestClient(app) as client:
        op = _new_op(client)
        bad = client.post(f"/agent/replay?op={op}", json={"steps": [
            {"action": "click", "selector": "#more"}, {"action": "script", "code": "alert(1)"}]})
        assert bad.status_code == 422 and "2번째" in bad.json()["detail"]
        assert client.get(f"/agent/poll.js?op={op}").text.count('"action"') == 0

        steps = [{"action": "click", "selector": "#more"}, {"action": "wait", "ms": 500},
                 {"action": "extract", "selector": "a.name", "fields": ["text", "href"]}]
        r = client.post(f"/agent/replay?op={op}", json={"steps": steps})
        assert r.status_code == 200 and r.json()["queued"] == 3
        poll = client.get(f"/agent/poll.js?op={op}").text
        assert poll.index('"click"') < poll.index('"wait"') < poll.index('"extract"')
