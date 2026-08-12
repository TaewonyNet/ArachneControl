# pyright: reportCallInDefaultInitializer=false, reportUnknownVariableType=false, reportUnknownMemberType=false, reportUnknownArgumentType=false, reportExplicitAny=false, reportAny=false
"""WebUI(관리 화면) — 탭: 현황 · 북마크릿 · 사이트 · 데이터 · 로그.

빌드 불요(바닐라 HTML/JS, 같은 오리진에서 fetch). 서버가 정적 서빙.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from arachne.adapters.log_buffer import LOG_BUFFER
from arachne.api.deps import CollectionRepo, get_repo, get_telemetry, TelemetryTracker
from arachne.config import settings

# 인증: admin_router는 main.py에서 blanket `Depends(require_admin)`로 보호된다.
# `/ui`(WebUI 셸) 면제는 require_admin 내부(_AUTH_EXEMPT_PATHS)에서 정식 처리한다.
# (구 import-시점 monkeypatch 제거 — 보안 정합성이 임포트 순서에 의존하지 않도록.)
router = APIRouter()


class TargetCreateRequest(BaseModel):
    host: str
    selector: str
    fields: list[str] = ["text"]


@router.post("/agent/targets")
async def create_target(
    body: TargetCreateRequest,
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """POST /agent/targets — 수집 사이트(타깃) 등록/수정. commands.js 가 즉시 반영."""
    return await repo.add_target(body.host, body.selector, body.fields)


@router.get("/agent/targets")
async def list_targets(
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """GET /agent/targets — 등록된 수집 사이트 목록."""
    return {"targets": await repo.list_targets()}


@router.delete("/agent/targets/{host}")
async def delete_target(
    host: str,
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """DELETE /agent/targets/{host} — 사이트 등록 해제(수집 데이터는 보존)."""
    removed = await repo.delete_target(host)
    return {"host": host, "removed": removed}


@router.get("/api/v1/collections")
async def list_collections(
    op: str | None = Query(None, description="operator token(주체) 필터"),
    limit: int = Query(50, ge=1, le=500),
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """GET /api/v1/collections — 최근 수집 데이터(WebUI 데이터 확인)."""
    rows = await repo.list_collections(op_id=op, limit=limit)
    return {"count": len(rows), "collections": rows}


@router.delete("/api/v1/collections")
async def delete_collection(
    task_id: str = Query(...),
    stage: str = Query(...),
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """DELETE /api/v1/collections?task_id=&stage= — 수집 데이터 1건 삭제."""
    return {"task_id": task_id, "stage": stage, "removed": await repo.delete_collection(task_id, stage)}


@router.post("/admin/reprocess")
async def reprocess_received(
    repo: CollectionRepo = Depends(get_repo),
    telemetry: TelemetryTracker = Depends(get_telemetry),
) -> dict[str, Any]:
    """POST /admin/reprocess — 'received'에 멈춘 수집을 'stored'로 복구(워커/큐 실패 복원)."""
    n = await repo.reprocess_received()
    if n:
        telemetry.increment("stored", n)
    return {"reprocessed": n}


@router.post("/admin/retention/purge")
async def purge_retention(
    days: int = Query(0, ge=0, description="0이면 RETENTION_DAYS 설정값 사용, 명시 시 그 값으로 즉시 실행"),
    repo: CollectionRepo = Depends(get_repo),
) -> dict[str, Any]:
    """POST /admin/retention/purge — received_at 기준 N일 지난 수집 데이터 일괄 삭제(specs/08 §3).
    `days` 생략 시 서버 설정(`RETENTION_DAYS`, 기본 0=무제한 보존)을 따른다."""
    effective_days = days if days > 0 else settings.RETENTION_DAYS
    purged = await repo.purge_older_than(effective_days)
    return {"days": effective_days, "purged": purged}


@router.get("/admin/logs")
async def get_logs(
    limit: int = Query(100, ge=1, le=500),
) -> dict[str, Any]:
    """GET /admin/logs — 서버 인메모리 로그(최근 limit개, WebUI 로그 확인)."""
    records = LOG_BUFFER.records(limit=limit)
    return {"count": len(records), "logs": records}


@router.get("/ui", response_class=HTMLResponse)
async def web_ui() -> HTMLResponse:
    """GET /ui — 관리 WebUI(탭 단일 페이지)."""
    return HTMLResponse(content=_UI_HTML)


_UI_HTML = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Arachne 관리</title>
<style>
  :root { --bg:#0f1115; --card:#1a1d24; --line:#2a2f3a; --fg:#e6e9ef; --mut:#9aa4b2; --accent:#1a73e8; --ok:#34a853; --warn:#f9ab00; }
  * { box-sizing:border-box; }
  body { margin:0; font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif; background:var(--bg); color:var(--fg); }
  header { padding:14px 20px; border-bottom:1px solid var(--line); display:flex; align-items:center; gap:10px; }
  header h1 { font-size:18px; margin:0; } header .v { color:var(--mut); font-size:12px; }
  nav { display:flex; gap:4px; padding:0 14px; border-bottom:1px solid var(--line); background:#0c0e12; position:sticky; top:0; z-index:5; flex-wrap:wrap; }
  nav button { background:none; border:none; color:var(--mut); padding:12px 16px; cursor:pointer; font:inherit; border-bottom:2px solid transparent; }
  nav button.on { color:var(--fg); border-bottom-color:var(--accent); }
  main { max-width:1000px; margin:0 auto; padding:20px; }
  .tab { display:none; } .tab.on { display:block; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px; margin-bottom:16px; }
  .card h2 { font-size:15px; margin:0 0 6px; } .card p.d { color:var(--mut); margin:0 0 12px; }
  label { display:block; color:var(--mut); font-size:12px; margin:8px 0 4px; }
  input, select, textarea { width:100%; padding:8px 10px; background:#0c0e12; border:1px solid var(--line); border-radius:6px; color:var(--fg); font:inherit; }
  textarea { resize:vertical; min-height:60px; font-family:ui-monospace,Consolas,monospace; font-size:12.5px; }
  button.btn { padding:8px 14px; background:var(--accent); color:#fff; border:none; border-radius:6px; cursor:pointer; font:inherit; }
  button.sec { background:#2a2f3a; color:var(--fg); border:none; border-radius:6px; padding:6px 12px; cursor:pointer; font:inherit; }
  button.danger { background:#3a2a2a; color:#f3b0b0; border:none; border-radius:6px; padding:6px 12px; cursor:pointer; font:inherit; }
  button.ghost { background:none; border:1px solid var(--line); color:var(--mut); border-radius:6px; padding:6px 10px; cursor:pointer; font:inherit; font-size:12.5px; }
  button:disabled { opacity:.45; cursor:not-allowed; }
  .row { display:flex; gap:8px; flex-wrap:wrap; align-items:end; }
  .row > div { flex:1; min-width:160px; }
  .tablewrap { overflow-x:auto; }
  @media (max-width:640px){ .row > div { flex:1 1 100%; } .row > button { width:100%; } main { padding:12px; } nav button { padding:10px 12px; } .card { overflow-x:auto; } table { min-width:520px; } }
  .stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; }
  .stat { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; }
  .stat .n { font-size:26px; font-weight:700; } .stat .l { color:var(--mut); font-size:12px; }
  .bm { display:inline-block; padding:6px 12px; background:var(--ok); color:#fff; border-radius:6px; text-decoration:none; font-weight:600; }
  table { width:100%; border-collapse:collapse; margin-top:12px; font-size:12.5px; }
  th, td { text-align:left; padding:7px 8px; border-bottom:1px solid var(--line); vertical-align:top; }
  th { color:var(--mut); font-weight:600; }
  pre { background:#0c0e12; border:1px solid var(--line); border-radius:6px; padding:10px; overflow:auto; max-height:380px; font-size:12px; margin:12px 0 0; }
  code { background:#0c0e12; padding:1px 5px; border-radius:4px; }
  .mut { color:var(--mut); } .ok { color:var(--ok); } .warn { color:var(--warn); }
  .tag { background:#0c0e12; border:1px solid var(--line); border-radius:4px; padding:1px 6px; font-size:11px; }
  .steps { display:grid; grid-template-columns:repeat(auto-fit,minmax(200px,1fr)); gap:10px; }
  .step { background:#0c0e12; border:1px solid var(--line); border-radius:8px; padding:12px; }
  .step b { color:var(--accent); }
  .badge { display:inline-block; padding:4px 8px; border-radius:4px; font-size:12px; font-weight:600; background:#0c0e12; border:1px solid var(--line); }
  .badge.ok { border-color:var(--ok); color:var(--ok); }
  .badge.warn { border-color:var(--warn); color:var(--warn); }
  .badge.muted { border-color:var(--line); color:var(--mut); }

  /* ---- 교정: 스키마 기반 동적 필드 ---- */
  .field-grid { display:flex; gap:10px; flex-wrap:wrap; align-items:end; }
  .field-grid .f { flex:1; min-width:170px; }
  .field-grid .f.f-selector { position:relative; }
  .selector-wrap { display:flex; gap:6px; }
  .selector-wrap input { flex:1; }
  .pickfield-btn { flex:0 0 auto; padding:8px 10px; background:#0c0e12; border:1px solid var(--line); border-radius:6px; color:var(--accent); cursor:pointer; font-size:13px; white-space:nowrap; }
  .pickfield-btn.on { background:var(--accent); color:#fff; border-color:var(--accent); animation:pickpulse 1.4s ease-in-out infinite; }
  @keyframes pickpulse { 0%,100%{opacity:1;} 50%{opacity:.55;} }
  .seg { display:flex; border:1px solid var(--line); border-radius:6px; overflow:hidden; }
  .seg button { flex:1; padding:8px 8px; background:#0c0e12; color:var(--mut); border:none; border-right:1px solid var(--line); font:inherit; font-size:12.5px; cursor:pointer; }
  .seg button:last-child { border-right:none; }
  .seg button.on { background:var(--accent); color:#fff; }
  .tags-input { display:flex; flex-wrap:wrap; gap:5px; padding:7px 8px; background:#0c0e12; border:1px solid var(--line); border-radius:6px; min-height:38px; }
  .tags-input input { flex:1; min-width:80px; border:none; background:none; padding:2px; }
  .chip { display:inline-flex; align-items:center; gap:5px; background:#1f2937; color:#cfe0ff; border:1px solid #2f3d52; border-radius:999px; padding:3px 6px 3px 10px; font-size:12px; white-space:nowrap; }
  .chip .x { cursor:pointer; opacity:.65; padding:0 3px; } .chip .x:hover { opacity:1; }
  .field-hint { color:var(--mut); font-size:11px; margin-top:3px; }
  .checkbox-row { display:flex; align-items:center; gap:6px; padding:8px 0 0; font-size:12.5px; color:var(--mut); cursor:pointer; }
  .checkbox-row input { width:auto; }

  .presets-row { display:flex; gap:8px; flex-wrap:wrap; margin:10px 0 4px; }
  .preset-btn { background:#12161d; border:1px dashed var(--line); color:var(--mut); border-radius:6px; padding:6px 11px; font-size:12px; cursor:pointer; }
  .preset-btn:hover { border-color:var(--accent); color:var(--fg); }

  #stepTable tr[draggable="true"] { cursor:grab; }
  #stepTable tr.dragging { opacity:.35; }
  #stepTable tr.editing-row { outline:2px solid var(--accent); outline-offset:-2px; }
  .drag-handle { color:var(--mut); cursor:grab; padding:0 4px; user-select:none; }
  .edit-panel-row td { background:#12161d; padding:14px 12px; }
  .edit-panel-actions { display:flex; gap:8px; margin-top:12px; }

  .highlight-hint { margin-top:10px; padding:9px 12px; background:rgba(52,168,83,0.12); border:1px solid rgba(52,168,83,0.35); border-radius:6px; font-size:12.5px; display:flex; align-items:center; justify-content:space-between; gap:10px; flex-wrap:wrap; }
</style>
</head>
<body>
<header style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;">
  <div style="display:flex;align-items:center;gap:10px;">
    <h1>🕷 Arachne 관리</h1>
    <span class="v" id="ver"></span>
  </div>
  <div style="display:flex;align-items:center;gap:8px;">
    <input id="token-input" type="password" placeholder="ADMIN_TOKEN" style="width:160px;padding:4px 8px;font-size:12px;margin:0;">
    <button class="btn" style="padding:4px 8px;font-size:12px;" onclick="saveTokenUi()">저장</button>
    <button class="danger" style="padding:4px 8px;font-size:12px;" onclick="clearTokenUi()">비우기</button>
  </div>
</header>
<div id="toast" style="position:fixed;bottom:20px;left:50%;transform:translateX(-50%);z-index:9999;color:#fff;padding:10px 16px;border-radius:8px;opacity:0;transition:opacity .3s;font-size:13px;pointer-events:none"></div>
<nav>
  <button id="nav-home" class="on" onclick="showTab('home')">현황</button>
  <button id="nav-bm"   onclick="showTab('bm')">북마크릿</button>
  <button id="nav-calib" onclick="showTab('calib')">교정</button>
  <button id="nav-site" onclick="showTab('site')">사이트</button>
  <button id="nav-data" onclick="showTab('data')">데이터</button>
  <button id="nav-log"  onclick="showTab('log')">로그</button>
</nav>
<main>

  <!-- 현황 -->
  <section id="tab-home" class="tab on">
    <div id="homeCta" style="margin-bottom:16px"></div>
    <div class="card">
      <h2>공개 URL 터널 상태</h2>
      <div id="tunnelStatus"><span class="badge muted">조회 중...</span></div>
    </div>
    <div class="stats" style="margin-bottom:16px">
      <div class="stat"><div class="n" id="sOps">–</div><div class="l">운영중 북마크릿</div></div>
      <div class="stat"><div class="n" id="sSites">–</div><div class="l">등록 사이트</div></div>
      <div class="stat"><div class="n" id="sCols">–</div><div class="l">수집 데이터(최근)</div></div>
      <div class="stat"><div class="n" id="sProc">–</div><div class="l">처리(완료/수신)</div></div>
      <div class="stat"><div class="n" id="sErr">–</div><div class="l">오류</div></div>
    </div>
    <div class="card">
      <h2>사용 흐름</h2>
      <div class="steps">
        <div class="step"><b>1. 북마크릿 만들기</b><br>북마크릿 탭에서 생성 → 브라우저 북마크 바에 드래그.</div>
        <div class="step"><b>2. 대상에서 클릭</b><br>수집할 페이지를 열고 북마크릿 클릭 → 교정 탭에 🟢 연결.</div>
        <div class="step"><b>3. 교정(레시피)</b><br>교정 탭에서 동작(클릭·스크롤…)+목록 가져오기를 구성·테스트·저장.</div>
        <div class="step"><b>4. 데이터 확인</b><br>데이터 탭에서 수집 결과 조회. 로그 탭에서 동작 추적.</div>
      </div>
      <p class="mut" style="margin-top:12px">※ 데이터는 서버 DB(<code>collections</code>)에 저장됩니다. 사이트를 등록하지 않으면 북마크릿을 눌러도 수집할 게 없습니다.</p>
    </div>
  </section>

  <!-- 북마크릿 -->
  <section id="tab-bm" class="tab">
    <div class="card">
      <h2>활용 가이드 — 일반형 vs CSP 우회형</h2>
      <div class="steps">
        <div class="step"><b>🕷 일반형(기본)</b><br>대부분 사이트에서 이걸로 충분합니다. 가볍고, 로더
          로직이 바뀌어도 서버만 갱신하면 재등록 없이 그대로 씀.</div>
        <div class="step"><b>🕷 CSP 우회형</b><br>일반형 클릭 후 <b>4초 안에 "로더 연결 실패" 알림창</b>이
          뜨면 이 사이트가 외부 스크립트를 막고 있는 겁니다(CSP script-src). CSP 우회형을 대신 눌러보세요
          — 로더 전체를 북마크릿에 통째로 담아 실행해 그 제한을 피해갑니다. 무거운 대신 더 많은
          사이트에서 뜸.</div>
        <div class="step"><b>⚠ 그래도 안 될 때</b><br>CSP 우회형을 눌렀는데 화면 <b>하단에 빨간
          배너</b>가 뜨면, 로더는 떴지만 서버와 계속 통신은 안 되는 겁니다 — 이 사이트는 통신 채널까지
          막혀 있어(github·트위터급) 북마크릿만으로는 완전히는 못 뚫습니다. 재연결되면 배너는 자동으로
          사라집니다.</div>
        <div class="step"><b>연결 확인</b><br>교정 탭에서 🟢 연결 표시로 실제 통신 여부를 최종
          확인하세요 — 알림창·배너가 안 떴어도 🟢가 없으면 아직 연결 안 된 상태입니다.</div>
      </div>
    </div>
    <div class="card">
      <h2>새 북마크릿 생성</h2>
      <p class="d">생성 후 나오는 초록 버튼을 브라우저 <b>북마크 바로 드래그</b>하세요. 한 번 등록하면 영구 사용.</p>
      <div class="row">
        <div><label>라벨(선택)</label><input id="opLabel" placeholder="예: 뉴스수집-태원"></div>
        <button class="btn" onclick="makeOp()">생성</button>
      </div>
      <div id="opResult" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <h2>운영중인 북마크릿</h2>
      <p class="d">발급된 북마크릿(주체)과 누적 수집 건수. 북마크릿 칸을 북마크 바로 드래그해 재사용.</p>
      <table id="opTable"></table>
    </div>
  </section>

  <!-- 교정 (액션 타임라인) -->
  <section id="tab-calib" class="tab">
    <div class="card">
      <h2>라이브 교정 <span id="calibConn" class="tag">⚪ 연결 안 됨</span></h2>
      <p class="d" id="calibOpLabel">북마크릿 탭에서 "교정"을 누르면 여기로 들어옵니다.</p>
      <div class="row">
        <div><label>교정할 북마크릿(op) — 새로고침 후 여기서 다시 선택</label>
          <select id="calibOpSel"></select></div>
        <button class="sec" onclick="selectCalibOp()">이 op 교정</button>
      </div>
      <p class="mut">① 대상 페이지에서 북마크릿 클릭(🟢 연결) → ② 변형 액션 단계를 쌓고 각 단계 <b>테스트</b>(행위 검증) → ③ 마지막 <b>추출</b> → ④ <b>전체 재생</b>으로 목록 확인 → ⑤ <b>레시피 저장</b>.</p>
      <div class="row">
        <input id="calibUrl" placeholder="대상 URL(선택)"><button class="sec" onclick="openTargetWindow()">창 열기(나란히)</button>
        <button class="sec" id="focusTargetBtn" onclick="focusTargetWindow()" disabled title="먼저 '창 열기'로 대상을 열어야 합니다">🔎 대상 창 보기</button>
        <span class="mut" id="pickedSel"></span>
      </div>
    </div>

    <div class="card">
      <h2>액션 타임라인 <span class="mut">(변형 → 추출)</span></h2>
      <div class="tablewrap"><table id="stepTable"></table></div>
      <div id="highlightHint" class="highlight-hint" style="display:none">
        <span id="highlightHintMsg">🟢 대상 페이지에서 결과가 초록으로 표시됩니다.</span>
        <button class="sec" onclick="focusTargetWindow()">확인하기</button>
      </div>

      <div class="presets-row">
        <span class="mut" style="font-size:12px;align-self:center">빠른 시작:</span>
        <button class="preset-btn" onclick="addPreset(0)">↕→📋 스크롤 후 추출</button>
        <button class="preset-btn" onclick="addPreset(1)">👆→⏳→📋 더보기 클릭 후 추출</button>
        <button class="preset-btn" onclick="addPreset(2)">🪟 iframe 상세 추출</button>
      </div>

      <h3 style="font-size:13px;color:var(--mut);margin:14px 0 6px;font-weight:600">새 단계 추가</h3>
      <div class="row" style="margin-bottom:6px">
        <div style="flex:0 0 220px"><label>동작</label>
          <select id="stAction" onchange="renderAddFields()">
            <option value="extract">📋 목록 가져오기 (추출)</option>
            <option value="read_clipboard">📎 클립보드 읽기 (실험적)</option>
            <option value="fetch_image">🖼 바이너리 업로드 (img src 경유, 실험적)</option>
            <option value="frame_extract">🪟 iframe 추출 (같은 출처 상세)</option>
            <option value="frame_tour">🪟 iframe 전면 순회 (다중 상세)</option>
            <option value="click">👆 클릭 (변형)</option>
            <option value="type">✍ 텍스트 입력 (변형)</option>
            <option value="scroll">↕ 스크롤 (변형)</option>
            <option value="swipe">↔ 밀기/슬라이드 (변형)</option>
            <option value="hover">🖱 호버 (변형)</option>
            <option value="wait">⏳ 기다리기 (변형)</option>
            <option value="drag">✋ 드래그 (변형)</option>
          </select>
        </div>
      </div>
      <div id="addFieldsContainer" class="field-grid"></div>
      <div class="row" style="margin-top:10px">
        <button class="btn" onclick="addStep()">단계 추가</button>
      </div>
      <div class="row" style="margin-top:14px">
        <button class="btn" onclick="replayAll()">전체 재생</button>
        <span class="mut" id="replayMsg"></span>
      </div>
    </div>

    <div class="card">
      <h2>최신 검증/추출 <span class="mut" id="calibResMeta"></span></h2>
      <table id="calibResTable"></table>
    </div>

    <div class="card" id="blobResultCard" style="display:none">
      <h2>바이너리 업로드 결과 <span class="mut">(fetch_image — 이미지 한정 아님, img src만 있으면 어떤 바이너리든)</span></h2>
      <div id="blobResultBody"></div>
    </div>

    <div class="card">
      <h2>레시피 저장</h2>
      <div class="row">
        <div><label>이름</label><input id="recName" placeholder="예: 랭킹 목록"></div>
        <div><label>대상 호스트</label><input id="recHost" placeholder="m.news.nate.com"></div>
        <button class="btn" onclick="saveRecipe()">레시피 저장</button>
        <span class="mut" id="recMsg"></span>
      </div>
      <table id="recipeList"></table>
    </div>
  </section>

  <!-- 사이트 -->
  <section id="tab-site" class="tab">
    <div class="card">
      <h2 id="siteFormTitle">사이트 추가 <span class="mut" style="font-weight:400;font-size:12px">— 셀렉터 1개 간단 수집</span></h2>
      <p class="d">셀렉터 1개로 바로 수집(빠름). <b>클릭·스크롤 등 여러 단계가 필요하면 → 교정 탭</b>에서 레시피를 만드세요.</p>
      <div class="row">
        <div><label>호스트네임</label><input id="tHost" placeholder="m.news.nate.com"></div>
        <div><label>CSS 셀렉터</label><input id="tSel" placeholder='li a[href*="/view/"]'></div>
        <div><label>필드(쉼표)</label><input id="tFields" value="text,href"></div>
        <button class="btn" onclick="addTarget()">저장</button>
        <button class="sec" onclick="clearSiteForm()">비우기</button>
      </div>
      <div id="tResult" style="margin-top:8px"></div>
    </div>
    <div class="card">
      <h2>등록된 사이트</h2>
      <table id="tTable"></table>
    </div>
  </section>

  <!-- 데이터 -->
  <section id="tab-data" class="tab">
    <div class="card">
      <h2>수집 데이터</h2>
      <p class="d">북마크릿으로 모은 데이터. op_id로 주체별 필터링.</p>
      <div class="row">
        <div><label>op_id 필터(선택)</label><input id="cOp" placeholder="op_..."></div>
        <button class="btn" onclick="loadData()">조회</button>
        <button class="sec" onclick="document.getElementById('cOp').value='';loadData()">전체</button>
      </div>
      <table id="cTable"></table>
    </div>
  </section>

  <!-- 로그 -->
  <section id="tab-log" class="tab">
    <div class="card">
      <h2>서버 로그</h2>
      <div class="row">
        <button class="sec" onclick="loadLogs()">새로고침</button>
        <span class="mut" id="logMeta"></span>
      </div>
      <pre id="logPre">(새로고침을 누르세요)</pre>
    </div>
  </section>

</main>
<script>
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
let TOKEN = '';
const urlToken = new URLSearchParams(location.search).get('token');
if (urlToken) {
  TOKEN = urlToken;
  try {
    localStorage.setItem('arachne_admin_token', urlToken);
  } catch (e) {
    console.error(e);
  }
  try {
    const newUrl = new URL(location.href);
    newUrl.searchParams.delete('token');
    history.replaceState(null, '', newUrl.pathname + newUrl.search + newUrl.hash);
  } catch (e) {
    console.error(e);
  }
} else {
  try {
    TOKEN = localStorage.getItem('arachne_admin_token') || '';
  } catch (e) {
    TOKEN = '';
    console.error(e);
  }
}

function withTok(u){ if(!TOKEN) return u; return u + (u.indexOf('?')>=0?'&':'?') + 'token=' + encodeURIComponent(TOKEN); }

function saveTokenUi() {
  const val = $('token-input').value.trim();
  TOKEN = val;
  try {
    localStorage.setItem('arachne_admin_token', val);
    showToast('토큰 저장됨', true);
  } catch (e) {
    showToast('토큰 저장 실패: ' + e.message, false);
  }
  const activeBtn = document.querySelector('nav button.on');
  if (activeBtn) {
    showTab(activeBtn.id.replace('nav-', ''));
  }
}

function clearTokenUi() {
  TOKEN = '';
  $('token-input').value = '';
  try {
    localStorage.removeItem('arachne_admin_token');
    showToast('토큰 비워짐', true);
  } catch (e) {
    showToast('토큰 삭제 실패: ' + e.message, false);
  }
  const activeBtn = document.querySelector('nav button.on');
  if (activeBtn) {
    showTab(activeBtn.id.replace('nav-', ''));
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const tokenInput = $('token-input');
  if (tokenInput) {
    tokenInput.value = TOKEN;
  }
});
let _toastTimer=null;
function showToast(msg, ok){
  const t=$('toast'); t.textContent=msg; t.style.background=ok?'var(--ok)':'#b3261e'; t.style.opacity='1';
  if(_toastTimer) clearTimeout(_toastTimer); _toastTimer=setTimeout(()=>{t.style.opacity='0';}, 3000);
}
async function jreq(u, opt){
  try{
    const r = await fetch(withTok(u), opt);
    if(!r.ok){ showToast('요청 실패 ('+r.status+') '+u.split('?')[0], false); }
    return await r.json();
  }catch(e){ showToast('통신 오류: '+(e.message||e), false); throw e; }
}
async function jget(u){ return jreq(u); }
async function jpost(u, b){ return jreq(u, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(b)}); }
async function jdel(u){ return jreq(u, {method:'DELETE'}); }

const LOADERS = { home:loadOverview, bm:loadOps, calib:initCalib, site:loadTargets, data:loadData, log:loadLogs };
function showTab(name){
  for(const t of document.querySelectorAll('.tab')) t.classList.remove('on');
  for(const b of document.querySelectorAll('nav button')) b.classList.remove('on');
  $('tab-'+name).classList.add('on'); $('nav-'+name).classList.add('on');
  if(name !== 'calib') stopCalibPoll();   // 교정 탭 벗어나면 폴링 중지
  (LOADERS[name]||function(){})();
}

async function loadOverview(){
  try {
    const [s, ops, tg, cols] = await Promise.all([
      jget('/status'), jget('/agent/operators'), jget('/agent/targets'), jget('/api/v1/collections?limit=500')
    ]);
    $('ver').textContent = 'v' + (s.version||'?');
    $('sOps').textContent = ops.operators.length;
    $('sSites').textContent = tg.targets.length;
    // 첫 방문(북마크릿 0) → 단일 CTA로 유도
    $('homeCta').innerHTML = (ops.operators.length===0)
      ? '<div class="card" style="border-color:var(--accent)"><h2>시작하기</h2><p class="d">아직 북마크릿이 없습니다. 하나 만들어 북마크 바에 등록하면 됩니다.</p><button class="btn" onclick="showTab(\\'bm\\')">➕ 첫 북마크릿 만들기</button></div>'
      : '';
    $('sCols').textContent = cols.count;
    $('sProc').textContent = (s.stored||0) + ' / ' + (s.received||0);
    $('sErr').textContent = s.errors||0;

    const tunnelBadge = {
      pending:   '<span class="badge warn">연결 중… ⏳</span>',
      connected: `<span class="badge ok">🟢 ${esc(s.base_url || '')}</span>`,
      static:    `<span class="badge ok">🟢 ${esc(s.base_url || '')} (지정)</span>`,
      disabled:  '<span class="badge muted">⚪ 로컬 전용</span>',
      missing:   '<span class="badge warn">🟡 cloudflared 없음</span>',
      timeout:   '<span class="badge warn">🟡 터널 연결 실패</span>',
    }[s.tunnel_mode] || '<span class="badge muted">알 수 없음</span>';
    $('tunnelStatus').innerHTML = tunnelBadge;

    if (s.tunnel_mode === 'pending') {
      setTimeout(loadOverview, 5000);
    }
  } catch(e){}
}

let _ops = [];
async function makeOp(){
  const label = $('opLabel').value.trim();
  const res = await jpost('/agent/operators', {label: label || null});
  const a = document.createElement('a');
  a.className = 'bm'; a.textContent = '🕷 Arachne 수집'; a.setAttribute('href', res.bookmarklet); a.onclick = (e)=>e.preventDefault();
  const ai = document.createElement('a');
  ai.className = 'bm'; ai.textContent = '🕷 Arachne 수집(CSP 우회형)'; ai.setAttribute('href', res.bookmarklet_inline); ai.onclick = (e)=>e.preventDefault();
  const box = $('opResult');
  box.innerHTML = '<p>op_id: <code>'+esc(res.op_id)+'</code> <span class="mut">— 아래 버튼을 북마크 바로 드래그</span></p>'
    + '<p class="mut" style="font-size:12px">일반형이 안 뜨는 사이트(script-src가 외부 스크립트를 막는 곳)는 CSP 우회형을 대신 씁니다 — 로더가 통째로 박혀 무거운 대신 어디서든 뜸. D-csp-script-src 참고.</p>';
  box.appendChild(a);
  box.appendChild(ai);
  loadOps();
}
async function loadOps(){
  const res = await jget('/agent/operators'); _ops = res.operators;
  let h = '<tr><th>라벨</th><th>수집</th><th>마지막 활동</th><th>북마크릿</th><th>CSP우회형</th><th>관리</th></tr>';
  _ops.forEach((o,i) => {
    h += '<tr><td>'+esc(o.label||'(이름없음)')+'<div class="mut" style="font-size:11px"><code title="'+esc(o.op_id)+'">'+esc(o.op_id.slice(0,14))+'…</code></div></td>'
      + '<td>'+o.collection_count+'</td><td class="mut">'+esc((o.last_seen||'').slice(0,19))+'</td>'
      + '<td><a class="bm" id="bm'+i+'" href="#" onclick="return false">🕷 드래그</a></td>'
      + '<td><a class="bm" id="bmi'+i+'" href="#" onclick="return false">🕷 드래그</a></td>'
      + '<td><button class="btn" onclick="openCalib(\\''+esc(o.op_id)+'\\')">교정</button> '
      + '<button class="sec" onclick="renameOp(\\''+esc(o.op_id)+'\\')">수정</button> '
      + '<button class="danger" onclick="delOp(\\''+esc(o.op_id)+'\\')">삭제</button></td></tr>';
  });
  $('opTable').innerHTML = _ops.length ? h : '<tr><td class="mut">운영중 북마크릿 없음 — 위에서 생성하세요.</td></tr>';
  _ops.forEach((o,i) => {
    const a = $('bm'+i); if(a) a.setAttribute('href', o.bookmarklet);
    const ai = $('bmi'+i); if(ai) ai.setAttribute('href', o.bookmarklet_inline);
  });
}
async function renameOp(op){
  const cur = (_ops.find(x=>x.op_id===op)||{}).label || '';
  const v = prompt('북마크릿 라벨', cur);
  if(v===null) return;
  await jreq('/agent/operators/'+encodeURIComponent(op), {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({label:v})});
  showToast('라벨 수정됨', true); loadOps();
}
async function delOp(op){
  await jdel('/agent/operators/'+encodeURIComponent(op));
  showToast('북마크릿 삭제됨', true); loadOps();
}

let _targets = [];
async function addTarget(){
  const host = $('tHost').value.trim(), selector = $('tSel').value.trim();
  const fields = $('tFields').value.split(',').map(s=>s.trim()).filter(Boolean);
  if(!host || !selector){ $('tResult').innerHTML = '<span class="warn">호스트·셀렉터는 필수입니다.</span>'; return; }
  await jpost('/agent/targets', {host, selector, fields});
  $('tResult').innerHTML = '<span class="ok">저장됨: '+esc(host)+'</span>';
  clearSiteForm(); loadTargets();
}
function clearSiteForm(){ $('tHost').value=''; $('tSel').value=''; $('tFields').value='text,href'; $('siteFormTitle').textContent='사이트 추가'; }
function editTarget(host){
  const t = _targets.find(x=>x.host===host); if(!t) return;
  $('tHost').value = t.host; $('tSel').value = t.selector; $('tFields').value = (t.fields||[]).join(',');
  $('siteFormTitle').textContent = '사이트 수정: ' + host;
  window.scrollTo(0,0);
}
async function delTarget(host){
  await jdel('/agent/targets/' + encodeURIComponent(host));
  loadTargets();
}
async function loadTargets(){
  const res = await jget('/agent/targets'); _targets = res.targets;
  let h = '<tr><th>호스트</th><th>셀렉터</th><th>필드</th><th>등록</th><th></th></tr>';
  for(const t of _targets){
    h += '<tr><td>'+esc(t.host)+'</td><td><code>'+esc(t.selector)+'</code></td><td>'+esc((t.fields||[]).join(', '))
      + '</td><td class="mut">'+esc(t.created_at)+'</td><td>'
      + '<button class="sec" onclick="editTarget(\\''+esc(t.host)+'\\')">수정</button> '
      + '<button class="danger" onclick="delTarget(\\''+esc(t.host)+'\\')">삭제</button></td></tr>';
  }
  $('tTable').innerHTML = _targets.length ? h : '<tr><td class="mut">등록된 사이트 없음</td></tr>';
}

async function loadData(){
  const op = $('cOp').value.trim();
  const res = await jget('/api/v1/collections?limit=50' + (op ? '&op='+encodeURIComponent(op) : ''));
  let h = '<tr><th>시각</th><th>대상</th><th>상태</th><th>수집 내용</th><th></th></tr>';
  for(const c of res.collections){
    const items = (c.payload && c.payload.items) || [];
    const summary = items.length ? (items.length+'개 항목') : '값 1건';
    const pretty = JSON.stringify(c.payload, null, 1);
    const cell = '<details><summary style="cursor:pointer">'+esc(summary)+'</summary>'
      + '<pre style="margin:6px 0 0;max-height:200px;white-space:pre-wrap">'+esc(pretty)+'</pre></details>';
    h += '<tr><td class="mut">'+esc((c.received_at||'').slice(0,19))+'</td>'
      + '<td title="site_id: '+esc(c.site_id||'-')+'">'+esc(c.target)+'</td>'
      + '<td>'+(c.status==='stored'?'<span class="ok">완료</span>':esc(c.status))+'</td>'
      + '<td>'+cell+'</td>'
      + '<td><button class="danger" onclick="delData(\\''+esc(c.task_id)+'\\',\\''+esc(c.stage)+'\\')">삭제</button></td></tr>';
  }
  $('cTable').innerHTML = res.collections.length ? h : '<tr><td class="mut">데이터 없음 — 교정 탭에서 레시피를 만들고 그 사이트에서 북마크릿을 클릭하세요.</td></tr>';
}
async function delData(taskId, stage){
  await jdel('/api/v1/collections?task_id='+encodeURIComponent(taskId)+'&stage='+encodeURIComponent(stage));
  showToast('데이터 삭제됨', true); loadData();
}

async function loadLogs(){
  const res = await jget('/admin/logs?limit=100');
  $('logMeta').textContent = res.count + '건';
  $('logPre').textContent = res.logs.map(l => '['+l.time+'] '+l.level+' '+l.message).join('\\n') || '(로그 없음)';
}

// =======================================================================
// 교정 콘솔 (액션 타임라인) — 표준화된 필드 스키마(ACTION_SCHEMA) 기반
// -----------------------------------------------------------------------
// 이전엔 액션별로 서로 다른 의미를 갖는 범용 입력칸(arg/arg2/arg3/arg4)을
// stepFormSpec()/buildStep()/stepToForm() 세 함수에 각각 손으로 분기해뒀다.
// 이제는 액션 하나 = 스키마 엔트리 하나(필드 정의 + payload 왕복 변환)로
// 합쳐, 폼 렌더링·payload 생성·기존 값 복원이 항상 같은 소스에서 나온다.
// =======================================================================
const ACTION_SCHEMA = {
  extract: { label:'📋 목록 가져오기 (추출)', category:'extract',
    fields:[
      {key:'selector', type:'selector', label:'가져올 목록 셀렉터', placeholder:'li a[href*="/view/"]', required:true},
      {key:'fields', type:'tags', label:'필드', placeholder:'text, href … Enter로 추가', default:['text','href']},
    ],
    toPayload:function(v){ return {action:'extract', selector:v.selector||'', fields:(v.fields&&v.fields.length)?v.fields:['text','href']}; },
    fromPayload:function(s){ return {selector:s.selector||'', fields:s.fields||['text','href']}; },
    summary:function(s){ return (s.fields||[]).join(', '); },
  },
  read_clipboard: { label:'📎 클립보드 읽기 (실험적)', category:'extract',
    fields:[],
    toPayload:function(){ return {action:'read_clipboard'}; },
    fromPayload:function(){ return {}; },
    summary:function(){ return 'clipboard-read 권한·탭 포커스 필요'; },
  },
  fetch_image: { label:'🖼 바이너리 업로드 (img src 경유, 실험적)', category:'extract',
    fields:[
      {key:'selector', type:'selector', label:'img 요소 셀렉터(src만 있으면 이미지가 아니어도 됨)', placeholder:'img.result', required:true},
    ],
    toPayload:function(v){ return {action:'fetch_image', selector:v.selector||''}; },
    fromPayload:function(s){ return {selector:s.selector||''}; },
    summary:function(){ return '세션 쿠키 포함 fetch → 서버 업로드(이미지 한정 아님)'; },
  },
  frame_extract: { label:'🪟 iframe 추출 (같은 출처 상세)', category:'extract',
    fields:[
      {key:'url', type:'text', label:'대상 상세 URL(같은 출처)', placeholder:'https://site/detail/1', required:true},
      {key:'selector', type:'selector', label:'셀렉터', placeholder:'.headline', required:true},
      {key:'fields', type:'tags', label:'필드', default:['text']},
      {key:'wait_ms', type:'number', label:'로드 대기(ms)', default:6000},
    ],
    toPayload:function(v){ return {action:'frame_extract', url:v.url||'', selector:v.selector||'',
      fields:(v.fields&&v.fields.length)?v.fields:['text'], wait_ms:v.wait_ms?parseInt(v.wait_ms,10):6000}; },
    fromPayload:function(s){ return {url:s.url||'', selector:s.selector||'', fields:s.fields||['text'],
      wait_ms:s.wait_ms!=null?s.wait_ms:6000}; },
    summary:function(s){ return s.url||''; },
  },
  frame_tour: { label:'🪟 iframe 전면 순회 (다중 상세)', category:'extract',
    fields:[
      {key:'urls', type:'urllist', label:'대상 상세 URL 목록(줄마다 하나)', placeholder:'https://site/detail/1\\nhttps://site/detail/2', required:true},
      {key:'selector', type:'selector', label:'각 상세의 셀렉터', placeholder:'.headline', required:true},
      {key:'fields', type:'tags', label:'필드', default:['text']},
      {key:'dwell_ms', type:'number', label:'페이지당 체류(ms)', default:1500},
      {key:'wait_ms', type:'number', label:'로드 대기(ms)', default:6000},
    ],
    toPayload:function(v){ return {action:'frame_tour', urls:v.urls||[], selector:v.selector||'',
      fields:(v.fields&&v.fields.length)?v.fields:['text'],
      dwell_ms:v.dwell_ms?parseInt(v.dwell_ms,10):1500, wait_ms:v.wait_ms?parseInt(v.wait_ms,10):6000}; },
    fromPayload:function(s){ return {urls:s.urls||[], selector:s.selector||'', fields:s.fields||['text'],
      dwell_ms:s.dwell_ms!=null?s.dwell_ms:1500, wait_ms:s.wait_ms!=null?s.wait_ms:6000}; },
    summary:function(s){ return (s.urls||[]).length+'개 URL'; },
  },
  click: { label:'👆 클릭 (변형)', category:'transform',
    fields:[{key:'selector', type:'selector', label:'대상 셀렉터', placeholder:'.more · #btn', required:true}],
    toPayload:function(v){ return {action:'click', selector:v.selector||''}; },
    fromPayload:function(s){ return {selector:s.selector||''}; },
    summary:function(){ return ''; },
  },
  hover: { label:'🖱 호버 (변형)', category:'transform',
    fields:[{key:'selector', type:'selector', label:'대상 셀렉터', placeholder:'.more · #btn', required:true}],
    toPayload:function(v){ return {action:'hover', selector:v.selector||''}; },
    fromPayload:function(s){ return {selector:s.selector||''}; },
    summary:function(){ return ''; },
  },
  scroll: { label:'↕ 스크롤 (변형)', category:'transform',
    fields:[
      {key:'mode', type:'enum', label:'어디까지 스크롤?', default:'bottom',
        options:[{v:'bottom',l:'끝까지'},{v:'selector',l:'셀렉터'},{v:'px',l:'픽셀'}]},
      {key:'value', type:'dynamic', dependsOn:'mode', variants:{
        bottom:null,
        selector:{type:'selector', label:'대상 셀렉터', placeholder:'#more'},
        px:{type:'number', label:'픽셀(px)', placeholder:'800', default:800},
      }},
    ],
    toPayload:function(v){
      if(v.mode==='px'){ return {action:'scroll', by:v.value?parseInt(v.value,10):800}; }
      return {action:'scroll', to: v.mode==='bottom' ? 'bottom' : (v.value||'')};
    },
    fromPayload:function(s){
      if(s.by!=null){ return {mode:'px', value:String(s.by)}; }
      if(s.to==='bottom' || !s.to){ return {mode:'bottom', value:''}; }
      return {mode:'selector', value:s.to};
    },
    summary:function(s){ return s.by!=null ? ('by '+s.by+'px') : ('→ '+(s.to||'bottom')); },
  },
  swipe: { label:'↔ 밀기/슬라이드 (변형)', category:'transform',
    fields:[
      {key:'selector', type:'selector', label:'슬라이드 컨테이너 셀렉터', placeholder:'#rail', required:true},
      {key:'times', type:'number', label:'횟수', default:3},
    ],
    toPayload:function(v){ return {action:'swipe', selector:v.selector||'', direction:'left', times:v.times?parseInt(v.times,10):3}; },
    fromPayload:function(s){ return {selector:s.selector||'', times:s.times!=null?s.times:3}; },
    summary:function(s){ return (s.times!=null?s.times:1)+'회'; },
  },
  wait: { label:'⏳ 기다리기 (변형)', category:'transform',
    fields:[
      {key:'mode', type:'enum', label:'무엇을 기다릴까?', default:'selector',
        options:[{v:'selector',l:'요소'},{v:'ms',l:'시간(ms)'}]},
      {key:'value', type:'dynamic', dependsOn:'mode', variants:{
        selector:{type:'selector', label:'대기할 요소', placeholder:'#loaded'},
        ms:{type:'number', label:'밀리초', placeholder:'500', default:500},
      }},
    ],
    toPayload:function(v){
      if(v.mode==='ms'){ return {action:'wait', ms:v.value?parseInt(v.value,10):500}; }
      return {action:'wait', until:v.value||''};
    },
    fromPayload:function(s){
      if(s.ms!=null){ return {mode:'ms', value:String(s.ms)}; }
      return {mode:'selector', value:s.until||''};
    },
    summary:function(s){ return s.ms!=null ? (s.ms+'ms') : ('until '+(s.until||'')); },
  },
  drag: { label:'✋ 드래그 (변형)', category:'transform',
    fields:[
      {key:'from_sel', type:'selector', label:'시작 셀렉터', placeholder:'.from', required:true},
      {key:'to_sel', type:'selector', label:'끝 셀렉터', placeholder:'.to', required:true},
    ],
    toPayload:function(v){ return {action:'drag', from_sel:v.from_sel||'', to_sel:v.to_sel||''}; },
    fromPayload:function(s){ return {from_sel:s.from_sel||'', to_sel:s.to_sel||''}; },
    summary:function(s){ return '→ '+(s.to_sel||''); },
  },
  type: { label:'✍ 텍스트 입력 (변형)', category:'transform',
    fields:[
      {key:'selector', type:'selector', label:'입력 대상 셀렉터', placeholder:'textarea, [contenteditable]', required:true},
      {key:'text', type:'textarea', label:'입력할 텍스트', placeholder:'여기에 채울 텍스트…'},
      {key:'submit', type:'checkbox', label:'전송', hint:'입력 후 Enter 전송', default:false},
    ],
    toPayload:function(v){ return {action:'type', selector:v.selector||'', text:v.text||'', submit:!!v.submit}; },
    fromPayload:function(s){ return {selector:s.selector||'', text:s.text||'', submit:!!s.submit}; },
    summary:function(s){ const t=(s.text||'').slice(0,24); return t+(s.text&&s.text.length>24?'…':'')+(s.submit?' ⏎':''); },
  },
};

// 스키마의 default 값들을 모아 액션별 초기 폼 값을 만든다.
function defaultValuesFor(action){
  const schema = ACTION_SCHEMA[action]; const v = {};
  schema.fields.forEach(function(f){
    if(f.type==='dynamic'){
      const modeField = schema.fields.find(function(x){ return x.key===f.dependsOn; });
      v[f.dependsOn] = v[f.dependsOn] || (modeField && modeField.default) || '';
      const variant = f.variants[v[f.dependsOn]];
      v[f.key] = variant && variant.default!=null ? String(variant.default) : '';
    } else if(f.default!=null){
      v[f.key] = Array.isArray(f.default) ? f.default.slice() : f.default;
    } else {
      v[f.key] = f.type==='tags'||f.type==='urllist' ? [] : '';
    }
  });
  return v;
}

// ---- 필드 위젯 렌더링(순수 DOM, innerHTML 문자열이 아님 — 칩/세그먼트가 실제 이벤트를 가져야 해서) ----
function renderOneField(container, field, value, onChange){
  const wrap = document.createElement('div');
  wrap.className = 'f f-'+field.type;
  wrap.dataset.key = field.key;
  const label = document.createElement('label');
  label.textContent = field.label + (field.required ? ' *' : '');
  wrap.appendChild(label);

  if(field.type==='selector'){
    const row = document.createElement('div'); row.className = 'selector-wrap';
    const input = document.createElement('input');
    input.placeholder = field.placeholder||''; input.value = value||'';
    input.addEventListener('input', function(){ onChange(input.value); });
    const pickBtn = document.createElement('button'); pickBtn.type='button'; pickBtn.className='pickfield-btn';
    pickBtn.textContent = '🎯 픽'; pickBtn.title = '대상 페이지에서 요소를 클릭해 이 칸에 채우기';
    pickBtn.addEventListener('click', function(){ armPickFor(wrap, input, pickBtn); });
    row.appendChild(input); row.appendChild(pickBtn); wrap.appendChild(row);
    wrap._input = input;
  } else if(field.type==='text'){
    const input = document.createElement('input');
    input.placeholder = field.placeholder||''; input.value = value||'';
    input.addEventListener('input', function(){ onChange(input.value); });
    wrap.appendChild(input); wrap._input = input;
  } else if(field.type==='number'){
    const input = document.createElement('input'); input.type='number';
    input.placeholder = field.placeholder||''; input.value = value!=null&&value!=='' ? value : '';
    input.addEventListener('input', function(){ onChange(input.value); });
    wrap.appendChild(input); wrap._input = input;
  } else if(field.type==='urllist'){
    const ta = document.createElement('textarea');
    ta.placeholder = field.placeholder||'';
    ta.value = Array.isArray(value) ? value.join('\\n') : (value||'');
    ta.addEventListener('input', function(){
      onChange(ta.value.split('\\n').map(function(s){return s.trim();}).filter(Boolean));
    });
    wrap.appendChild(ta); wrap._input = ta;
  } else if(field.type==='textarea'){
    const ta = document.createElement('textarea');
    ta.placeholder = field.placeholder||''; ta.value = value||'';
    ta.addEventListener('input', function(){ onChange(ta.value); });
    wrap.appendChild(ta); wrap._input = ta;
  } else if(field.type==='checkbox'){
    const row = document.createElement('label'); row.className = 'checkbox-row';
    const cb = document.createElement('input'); cb.type = 'checkbox'; cb.checked = !!value;
    cb.addEventListener('change', function(){ onChange(cb.checked); });
    row.appendChild(cb); row.appendChild(document.createTextNode(field.hint||''));
    wrap.appendChild(row); wrap._input = cb;
  } else if(field.type==='tags'){
    const box = document.createElement('div'); box.className='tags-input';
    let tags = Array.isArray(value) ? value.slice() : [];
    function redraw(){
      box.innerHTML = '';
      tags.forEach(function(t, ti){
        const chip = document.createElement('span'); chip.className='chip';
        chip.appendChild(document.createTextNode(t));
        const x = document.createElement('span'); x.className='x'; x.textContent='✕';
        x.addEventListener('click', function(){ tags.splice(ti,1); redraw(); onChange(tags.slice()); });
        chip.appendChild(x); box.appendChild(chip);
      });
      const input = document.createElement('input');
      input.placeholder = tags.length ? '' : (field.placeholder||'입력 후 Enter');
      input.addEventListener('keydown', function(e){
        if((e.key==='Enter'||e.key===',') && input.value.trim()){
          e.preventDefault(); tags.push(input.value.trim().replace(/,$/,'')); input.value=''; redraw(); onChange(tags.slice());
        } else if(e.key==='Backspace' && !input.value && tags.length){
          tags.pop(); redraw(); onChange(tags.slice());
        }
      });
      box.appendChild(input);
    }
    redraw();
    wrap.appendChild(box);
  } else if(field.type==='enum'){
    const seg = document.createElement('div'); seg.className='seg';
    field.options.forEach(function(opt){
      const b = document.createElement('button'); b.type='button'; b.textContent=opt.l;
      if(opt.v===value) b.classList.add('on');
      b.addEventListener('click', function(){
        seg.querySelectorAll('button').forEach(function(x){x.classList.remove('on');});
        b.classList.add('on'); onChange(opt.v);
      });
      seg.appendChild(b);
    });
    wrap.appendChild(seg);
  }
  container.appendChild(wrap);
  return wrap;
}

// action + 현재 values → container를 채운다. onChange(key,val)로 상위에 값 변경을 알린다.
function renderActionFields(container, action, values, onFieldChange){
  container.innerHTML = '';
  const schema = ACTION_SCHEMA[action]; if(!schema) return;
  schema.fields.forEach(function(f){
    if(f.type==='dynamic'){
      const mode = values[f.dependsOn];
      const variant = f.variants[mode];
      if(!variant) return; // ex) scroll의 'bottom' 모드는 값 입력칸 자체가 없음
      renderOneField(container, Object.assign({key:f.key}, variant), values[f.key], function(v){
        onFieldChange(f.key, v);
      });
    } else {
      renderOneField(container, f, values[f.key], function(v){
        onFieldChange(f.key, v);
        if(f.type==='enum' && ACTION_SCHEMA[action].fields.some(function(x){return x.dependsOn===f.key;})){
          // 모드가 바뀌면(scroll/wait) 종속 필드를 그 모드의 기본값으로 다시 그린다.
          renderActionFields(container, action, values, onFieldChange);
        }
      });
    }
  });
}

// =======================================================================
// 픽 타겟팅 — 어느 필드가 "다음 클릭 결과"를 받을지 추적(여러 셀렉터 필드 대응)
// =======================================================================
let _pickActive = false;
let _pickTargetWrap = null;   // 현재 무장된 필드의 wrap div
let _pickTargetInput = null;
let _pickTargetBtn = null;

async function armPickFor(wrap, input, btn){
  if(_pickTargetBtn) _pickTargetBtn.classList.remove('on');
  _pickTargetWrap = wrap; _pickTargetInput = input; _pickTargetBtn = btn;
  btn.classList.add('on');
  if(!_pickActive){ await togglePick(); }
  showToast('🎯 대상 페이지에서 요소를 클릭하세요 → 이 칸에 자동으로 채워집니다', true);
}

// =======================================================================
// 새 단계 추가 패널
// =======================================================================
let _calibOp = '';
let _calibTimer = null;
let _steps = [];          // 변형 액션 단계 + 마지막 extract
let _lastPicked = '';     // 페이지에서 픽한 셀렉터(중복 토스트 방지용 비교)
let _editIdx = -1;        // 인라인 수정 중인 단계 인덱스(-1=없음)
let _editRecipeId = '';   // 불러온 레시피 id(저장 시 갱신)
let _addValues = {};      // 새 단계 추가 폼의 현재 값
let _targetWin = null;    // "창 열기"로 연 대상 창 참조

function openCalib(op){ _calibOp = op; _steps = []; _editIdx=-1; _editRecipeId=''; try{localStorage.setItem('arachne_calib_op', op);}catch(e){} showTab('calib'); }
function selectCalibOp(){ const v = $('calibOpSel').value; if(v) openCalib(v); }
async function loadCalibOps(){
  const res = await jget('/agent/operators');
  const sel = $('calibOpSel'); sel.innerHTML='';
  for(const o of (res.operators||[])){
    const opt=document.createElement('option'); opt.value=o.op_id;
    opt.textContent=(o.label?o.label+' · ':'')+o.op_id+' (수집 '+o.collection_count+')';
    if(o.op_id===_calibOp) opt.selected=true;
    sel.appendChild(opt);
  }
}
function initCalib(){
  // 새로고침 등으로 op가 비면 localStorage에서 복원
  if(!_calibOp){ try{ _calibOp = localStorage.getItem('arachne_calib_op') || ''; }catch(e){} }
  loadCalibOps();
  if(!_calibOp){
    $('calibOpLabel').innerHTML = '위에서 <b>교정할 북마크릿(op)</b>을 선택하거나, 북마크릿 탭에서 "교정"을 누르세요.';
    return;
  }
  $('calibOpLabel').innerHTML = '대상 op: <code>'+esc(_calibOp)+'</code> — 대상 페이지에서 <b>이 op의 북마크릿</b>을 클릭하세요. (다르면 위에서 op 변경)';
  _pickActive = false;
  renderAddFields(); renderSteps(); loadRecipes();
  refreshCalib(); stopCalibPoll();
  _calibTimer = setInterval(refreshCalib, 1500);  // 연결/검증 라이브 폴링(어드민 활성 유지)
}
function stopCalibPoll(){ if(_calibTimer){ clearInterval(_calibTimer); _calibTimer = null; } }

function renderAddFields(){
  const action = $('stAction').value;
  _addValues = defaultValuesFor(action);
  renderActionFields($('addFieldsContainer'), action, _addValues, function(key, val){ _addValues[key] = val; });
}

function addStep(){
  const action = $('stAction').value;
  const schema = ACTION_SCHEMA[action];
  const missing = schema.fields.filter(function(f){
    return f.required && !( _addValues[f.key] && (!Array.isArray(_addValues[f.key]) || _addValues[f.key].length) );
  });
  if(missing.length){ showToast('필수 항목을 채워주세요: '+missing.map(function(f){return f.label;}).join(', '), false); return; }
  const step = schema.toPayload(_addValues);
  _steps.push(step);
  renderAddFields();  // 폼을 기본값으로 리셋(같은 액션을 연달아 추가하기 쉽게 액션 선택은 유지)
  renderSteps();
  showToast('단계 추가됨: '+action, true);
}

function addPreset(idx){
  const presets = [
    [ {action:'scroll', to:'bottom'}, {action:'extract', selector:'', fields:['text','href']} ],
    [ {action:'click', selector:''}, {action:'wait', ms:500}, {action:'extract', selector:'', fields:['text','href']} ],
    [ {action:'frame_extract', url:'', selector:'', fields:['text'], wait_ms:6000} ],
  ];
  const chosen = presets[idx]; if(!chosen) return;
  chosen.forEach(function(s){ _steps.push(Object.assign({}, s)); });
  renderSteps();
  showToast('프리셋 추가됨 — 빈 셀렉터/URL 칸을 채워주세요', true);
}

function delStep(i){ _steps.splice(i,1); if(_editIdx===i){_editIdx=-1;} else if(_editIdx>i){_editIdx--;} renderSteps(); }
function dupStep(i){ _steps.splice(i+1, 0, JSON.parse(JSON.stringify(_steps[i]))); renderSteps(); }
function moveStep(i,d){ const j=i+d; if(j<0||j>=_steps.length) return; const t=_steps[i]; _steps[i]=_steps[j]; _steps[j]=t; if(_editIdx===i)_editIdx=j; else if(_editIdx===j)_editIdx=i; renderSteps(); }

function editStep(i){ _editIdx = (_editIdx===i) ? -1 : i; renderSteps(); }
function cancelEdit(){ _editIdx = -1; renderSteps(); }
function saveEdit(i){
  const action = _steps[i].action;
  const schema = ACTION_SCHEMA[action];
  const row = document.querySelector('.edit-panel-row[data-editing="'+i+'"] .field-grid');
  if(!row || !row._values){ _editIdx=-1; renderSteps(); return; }
  const missing = schema.fields.filter(function(f){
    return f.required && !( row._values[f.key] && (!Array.isArray(row._values[f.key]) || row._values[f.key].length) );
  });
  if(missing.length){ showToast('필수 항목을 채워주세요: '+missing.map(function(f){return f.label;}).join(', '), false); return; }
  _steps[i] = schema.toPayload(row._values);
  _editIdx = -1; renderSteps();
  showToast('단계 수정됨', true);
}

// ---- 드래그 재정렬 ----
let _dragFrom = -1;
function onRowDragStart(i, ev){ _dragFrom = i; ev.currentTarget.classList.add('dragging'); }
function onRowDragEnd(ev){ ev.currentTarget.classList.remove('dragging'); }
function onRowDragOver(ev){ ev.preventDefault(); }
function onRowDrop(i){
  if(_dragFrom<0 || _dragFrom===i) return;
  const item = _steps.splice(_dragFrom,1)[0];
  _steps.splice(i,0,item);
  if(_editIdx===_dragFrom) _editIdx=i;
  _dragFrom = -1; renderSteps();
}

// 행 첫 칸(인자) 표시값 + "필수인데 비어있음" 경고 여부.
// scroll/wait처럼 모드에 따라 셀렉터 없이도(픽셀·ms) 완결되는 액션은 경고 대상이 아니다 —
// 정적(고정) required 필드만 검사한다(동적 필드는 렌더링 시 항상 기본값이 채워지므로 제외).
function stepArgSummary(s){
  const schema = ACTION_SCHEMA[s.action];
  if(!schema) return {text:'', warn:false};
  const values = schema.fromPayload(s);
  // 'value'(scroll/wait 동적 필드)는 제외 — schema.summary()가 이미 그 값을 포함해 표현하므로
  // (예: "by 800px") 여기서 또 넣으면 같은 정보가 두 번 표시된다.
  const primary = values.selector || values.url || values.from_sel
    || (values.urls && values.urls.length && values.urls[0]) || '';
  const missingStatic = schema.fields.some(function(f){
    return f.type!=='dynamic' && f.required && !(values[f.key] && (!Array.isArray(values[f.key])||values[f.key].length));
  });
  return {text: primary || schema.summary(s) || '(값 없음)', warn: missingStatic && !primary};
}
function renderSteps(){
  const tbl = $('stepTable');
  let h = '<tr><th>#</th><th>액션</th><th>인자</th><th>순서 · 동작</th></tr>';
  _steps.forEach((s,i)=>{
    const schema = ACTION_SCHEMA[s.action] || {category:'transform', summary:function(){return '';}};
    const isEx = schema.category==='extract';
    const arg = stepArgSummary(s);
    // primary(선택자/URL 등)와 summary가 같은 내용을 가리키면(예: scroll by px) 중복 표시하지 않는다.
    const detail = schema.summary(s);
    const showDetail = detail && detail !== arg.text;
    h += '<tr draggable="true" ondragstart="onRowDragStart('+i+',event)" ondragend="onRowDragEnd(event)" '
      + 'ondragover="onRowDragOver(event)" ondrop="onRowDrop('+i+')"'
      + (isEx?' style="background:rgba(52,168,83,0.12)"':'')+(_editIdx===i?' class="editing-row"':'')+'>'
      + '<td><span class="drag-handle" title="드래그로 순서 변경">⠿</span>'+(i+1)+'</td>'
      + '<td><b>'+esc(s.action)+'</b>'+(isEx?' <span class="tag">추출(목록)</span>':' <span class="mut">변형</span>')+'</td>'
      + '<td><code'+(arg.warn?' style="color:var(--warn)"':'')+'>'+esc(arg.text)+'</code>'
      + (showDetail?' <span class="mut">'+esc(detail)+'</span>':'')+'</td>'
      + '<td>'
      + '<button class="sec" onclick="moveStep('+i+',-1)" title="위로">↑</button> '
      + '<button class="sec" onclick="moveStep('+i+',1)" title="아래로">↓</button> '
      + '<button class="sec" onclick="testStep('+i+')">테스트</button> '
      + '<button class="sec" onclick="editStep('+i+')">'+(_editIdx===i?'닫기':'수정')+'</button> '
      + '<button class="sec" onclick="dupStep('+i+')" title="복제">⎘</button> '
      + '<button class="danger" onclick="delStep('+i+')">삭제</button>'
      + '</td></tr>';
    if(_editIdx===i){
      h += '<tr class="edit-panel-row" data-editing="'+i+'"><td colspan="4">'
        + '<div class="field-grid" id="editFields'+i+'"></div>'
        + '<div class="edit-panel-actions">'
        + '<button class="btn" onclick="saveEdit('+i+')">저장</button>'
        + '<button class="ghost" onclick="cancelEdit()">취소</button>'
        + '</div></td></tr>';
    }
  });
  tbl.innerHTML = _steps.length ? h : '<tr><td class="mut">단계 없음 — 아래 "빠른 시작" 또는 폼에서 추가(변형 액션들 → 마지막에 extract)</td></tr>';

  if(_editIdx>=0){
    const s = _steps[_editIdx];
    const schema = ACTION_SCHEMA[s.action];
    const values = schema.fromPayload(s);
    const container = $('editFields'+_editIdx);
    if(container){
      container._values = values;
      renderActionFields(container, s.action, values, function(key, val){ container._values[key] = val; });
    }
  }
}

async function testStep(i){
  if(!_calibOp) return;
  await jpost('/agent/action?op='+encodeURIComponent(_calibOp), _steps[i]);
  const schema = ACTION_SCHEMA[_steps[i].action];
  if(schema && schema.category==='extract'){ showHighlightHint(); }
}
async function replayAll(){
  if(!_calibOp || !_steps.length){ $('replayMsg').textContent='단계를 먼저 추가하세요.'; return; }
  $('replayMsg').textContent='재생 중...';
  for(const st of _steps){ await jpost('/agent/action?op='+encodeURIComponent(_calibOp), st); await new Promise(r=>setTimeout(r,700)); }
  $('replayMsg').innerHTML='<span class="ok">재생 완료 — 아래 검증/추출 확인</span>';
  if(_steps.some(function(s){ const sc=ACTION_SCHEMA[s.action]; return sc&&sc.category==='extract'; })){ showHighlightHint(); }
}
function showHighlightHint(){
  $('highlightHintMsg').textContent = '🟢 대상 페이지에서 결과가 초록으로 표시됩니다.'
    + (_targetWin && !_targetWin.closed ? '' : ' (대상 창이 닫혀있다면 다시 여세요)');
  $('highlightHint').style.display = 'flex';
}

async function refreshCalib(){
  if(!_calibOp) return;
  const s = await jget('/agent/session?op='+encodeURIComponent(_calibOp));
  $('calibConn').textContent = s.connected ? '🟢 연결됨' : '⚪ 연결 안 됨';
  const res = s.last_result;
  // 클릭-픽 결과(셀렉터) 자동 반영 — 무장된 필드가 있으면 거기로, 없으면 안내만.
  if(res && res.selector && res.selector !== _lastPicked){
    _lastPicked = res.selector;
    $('pickedSel').textContent = '최근 픽: '+res.selector;
    if(_pickTargetInput){
      _pickTargetInput.value = res.selector;
      _pickTargetInput.dispatchEvent(new Event('input'));
    }
    if(!$('recHost').value && res.host) $('recHost').value = res.host;
    showToast('🎯 셀렉터 캡처됨: '+res.selector, true);
    if(_pickTargetBtn){ _pickTargetBtn.classList.remove('on'); _pickTargetBtn=null; _pickTargetWrap=null; _pickTargetInput=null; }
  }
  // 최신 액션 검증 메타
  const lv = (res && res.verify) || (res && res.payload) || {};
  $('calibResMeta').textContent = (res && res.action ? ('['+res.action+'] ') : '') + JSON.stringify(lv);
  // 목록 미리보기는 추출 결과(last_extract)에서 — 다른 액션 검증에 안 덮임
  const ex = s.last_extract;
  const items = ex ? ((ex.verify && ex.verify.sample) || (ex.payload && ex.payload.items) || []) : ((res && res.payload && res.payload.items) || []);
  let h = '<tr><th>field</th><th>value</th></tr>';
  for(const it of (items||[]).slice(0,40)) h += '<tr><td class="mut">'+esc(it.field)+'</td><td>'+esc(it.value)+'</td></tr>';
  $('calibResTable').innerHTML = (items&&items.length) ? h : '<tr><td class="mut">검증: '+esc(JSON.stringify(lv))+'</td></tr>';
  renderBlobResult(res);
}

// fetch_image 결과(바이너리 업로드 — img src를 통해 받은 것이면 이미지가 아니어도 됨) 렌더.
// 청크 경로(blob-chunk.json)는 verify.size가 없을 수 있어 있을 때만 표시.
function renderBlobResult(res){
  const card = $('blobResultCard'), body = $('blobResultBody');
  const v = res && res.action === 'fetch_image' ? (res.verify || {}) : null;
  if (!v || !v.ok || !v.blob_id) { card.style.display = 'none'; return; }
  card.style.display = '';
  const url = withTok('/agent/blob/' + encodeURIComponent(v.blob_id) + '?op=' + encodeURIComponent(_calibOp));
  const ct = v.content_type || 'application/octet-stream';
  const sizeText = typeof v.size === 'number' ? (Math.round(v.size / 1024) + ' KB') : '(크기 미상 — 청크 업로드 경로)';
  let h = '<p class="mut">blob_id: <code>' + esc(v.blob_id) + '</code> · content-type: <code>' + esc(ct) + '</code> · ' + sizeText + '</p>'
    + '<p><a class="btn" href="' + esc(url) + '" target="_blank" rel="noopener">⬇ 다운로드</a></p>';
  if (ct.indexOf('image/') === 0) {
    h += '<img src="' + esc(url) + '" style="max-width:100%;max-height:360px;border:1px solid var(--line);border-radius:6px" alt="fetch_image 결과 미리보기">';
  }
  body.innerHTML = h;
}

function openTargetWindow(){
  const u = $('calibUrl').value.trim(); if(!u) return;
  // 이름 있는 창으로 열어 재클릭 시 같은 창을 재사용(탭 난립 방지) + 화면 오른쪽에 나란히 배치.
  const w = Math.min(980, Math.round(screen.availWidth*0.55));
  const h = screen.availHeight;
  const left = Math.max(0, screen.availWidth - w);
  _targetWin = window.open(u, 'arachne_target', 'width='+w+',height='+h+',left='+left+',top=0');
  if(_targetWin){ $('focusTargetBtn').disabled = false; try{ _targetWin.focus(); }catch(e){} }
}
function focusTargetWindow(){
  if(_targetWin && !_targetWin.closed){ try{ _targetWin.focus(); }catch(e){} }
  else { showToast('대상 창이 닫혀 있습니다 — "창 열기"로 다시 여세요', false); }
}
async function togglePick(){
  if(!_calibOp) return;
  _pickActive = !_pickActive;
  await jpost('/agent/pick?op='+encodeURIComponent(_calibOp), {on:_pickActive});
  if(!_pickActive && _pickTargetBtn){ _pickTargetBtn.classList.remove('on'); _pickTargetBtn=null; _pickTargetWrap=null; _pickTargetInput=null; }
}

async function saveRecipe(){
  if(!_calibOp){ return; }
  const name = $('recName').value.trim();
  const host = $('recHost').value.trim();
  if(!name){ $('recMsg').innerHTML='<span class="warn">이름 필요</span>'; return; }
  if(!host){ $('recMsg').innerHTML='<span class="warn">적용 대상 호스트 필요</span>'; return; }
  const extract = _steps.filter(s=>ACTION_SCHEMA[s.action]&&ACTION_SCHEMA[s.action].category==='extract').pop() || null;
  const steps = _steps.filter(s=>!(ACTION_SCHEMA[s.action]&&ACTION_SCHEMA[s.action].category==='extract'));
  const body = {name, host, steps, extract};
  if(_editRecipeId) body.recipe_id = _editRecipeId;     // 불러온 레시피면 갱신
  const r = await jpost('/agent/recipes?op='+encodeURIComponent(_calibOp), body);
  _editRecipeId = r.recipe_id || _editRecipeId;
  $('recMsg').innerHTML='<span class="ok">저장됨: '+esc(r.name||name)+' → 적용 대상 '+esc(host)+'</span>';
  loadRecipes();
}
async function loadRecipes(){
  const res = await jget('/agent/recipes');  // 전체 레시피 목록
  let h = '<tr><th>이름</th><th>적용 대상(호스트)</th><th>구성</th><th>갱신</th><th>동작</th></tr>';
  for(const r of (res.recipes||[])){
    const where = r.host
      ? '<b title="내부 site_id: '+esc(r.site_id||'-')+'">'+esc(r.host)+'</b>'
      : '<span class="warn">호스트 미지정</span>';
    h += '<tr><td>'+esc(r.name)+'</td><td>'+where+'</td>'
      + '<td>'+((r.steps||[]).length)+'단계'+(r.extract?' + 추출':' (추출 없음)')+'</td>'
      + '<td class="mut">'+esc((r.updated_at||'').slice(0,19))+'</td>'
      + '<td><button class="sec" onclick="loadRecipeToTimeline(\\''+esc(r.recipe_id)+'\\')">불러오기</button> '
      + '<button class="danger" onclick="delRecipe(\\''+esc(r.recipe_id)+'\\')">삭제</button></td></tr>';
  }
  $('recipeList').innerHTML = (res.recipes&&res.recipes.length) ? h : '<tr><td class="mut">레시피 없음</td></tr>';
}
async function loadRecipeToTimeline(rid){
  const r = await jget('/agent/recipes/'+encodeURIComponent(rid));
  _steps = (r.steps||[]).slice();
  if(r.extract) _steps.push(r.extract);
  _editRecipeId = r.recipe_id; _editIdx=-1;
  $('recName').value = r.name||''; $('recHost').value = r.host||'';
  renderSteps();
  $('recMsg').innerHTML='<span class="ok">불러옴: '+esc(r.name)+' — 수정 후 저장하면 같은 레시피 갱신</span>';
}
async function delRecipe(rid){
  await jdel('/agent/recipes/'+encodeURIComponent(rid));
  if(_editRecipeId===rid){ _editRecipeId=''; }
  loadRecipes();
}

showTab('home');
</script>
</body>
</html>
"""
