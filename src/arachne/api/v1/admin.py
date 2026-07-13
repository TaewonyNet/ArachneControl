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
  input, select { width:100%; padding:8px 10px; background:#0c0e12; border:1px solid var(--line); border-radius:6px; color:var(--fg); font:inherit; }
  button.btn { padding:8px 14px; background:var(--accent); color:#fff; border:none; border-radius:6px; cursor:pointer; font:inherit; }
  button.sec { background:#2a2f3a; color:var(--fg); border:none; border-radius:6px; padding:6px 12px; cursor:pointer; font:inherit; }
  button.danger { background:#3a2a2a; color:#f3b0b0; border:none; border-radius:6px; padding:6px 12px; cursor:pointer; font:inherit; }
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
        <input id="calibUrl" placeholder="대상 URL(선택)"><button class="sec" onclick="openTargetWindow()">창 열기</button>
        <button class="sec" id="pickBtn" onclick="togglePick()">셀렉터 픽(페이지 클릭)</button>
        <span class="mut" id="pickedSel"></span>
      </div>
    </div>

    <div class="card">
      <h2>액션 타임라인 <span class="mut">(변형 → 추출)</span></h2>
      <table id="stepTable"></table>
      <div class="row" style="margin-top:10px">
        <div><label>동작</label>
          <select id="stAction" onchange="updateStepForm()">
            <option value="extract">📋 목록 가져오기 (추출)</option>
            <option value="frame_extract">🪟 iframe 추출 (같은 출처 상세)</option>
            <option value="click">👆 클릭 (변형)</option>
            <option value="scroll">↕ 스크롤 (변형)</option>
            <option value="swipe">↔ 밀기/슬라이드 (변형)</option>
            <option value="hover">🖱 호버 (변형)</option>
            <option value="wait">⏳ 기다리기 (변형)</option>
            <option value="drag">✋ 드래그 (변형)</option>
          </select>
        </div>
        <div><label id="stArgLabel">가져올 목록 셀렉터</label><input id="stArg" placeholder='li a[href*="/view/"]'></div>
        <div id="stArg2Wrap"><label id="stArg2Label">필드(쉼표)</label><input id="stArg2" placeholder="text,href"></div>
        <div id="stArg3Wrap" style="display:none"><label id="stArg3Label">필드(쉼표)</label><input id="stArg3" placeholder="text"></div>
        <div id="stArg4Wrap" style="display:none"><label id="stArg4Label">대기(ms)</label><input id="stArg4" placeholder="6000"></div>
        <button class="btn" id="addStepBtn" onclick="addStep()">단계 추가</button>
      </div>
      <div class="row" style="margin-top:10px">
        <button class="btn" onclick="replayAll()">전체 재생</button>
        <span class="mut" id="replayMsg"></span>
      </div>
    </div>

    <div class="card">
      <h2>최신 검증/추출 <span class="mut" id="calibResMeta"></span></h2>
      <table id="calibResTable"></table>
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
  const box = $('opResult'); box.innerHTML = '<p>op_id: <code>'+esc(res.op_id)+'</code> <span class="mut">— 아래 버튼을 북마크 바로 드래그</span></p>';
  box.appendChild(a);
  loadOps();
}
async function loadOps(){
  const res = await jget('/agent/operators'); _ops = res.operators;
  let h = '<tr><th>라벨</th><th>수집</th><th>마지막 활동</th><th>북마크릿</th><th>관리</th></tr>';
  _ops.forEach((o,i) => {
    h += '<tr><td>'+esc(o.label||'(이름없음)')+'<div class="mut" style="font-size:11px"><code title="'+esc(o.op_id)+'">'+esc(o.op_id.slice(0,14))+'…</code></div></td>'
      + '<td>'+o.collection_count+'</td><td class="mut">'+esc((o.last_seen||'').slice(0,19))+'</td>'
      + '<td><a class="bm" id="bm'+i+'" href="#" onclick="return false">🕷 드래그</a></td>'
      + '<td><button class="btn" onclick="openCalib(\\''+esc(o.op_id)+'\\')">교정</button> '
      + '<button class="sec" onclick="renameOp(\\''+esc(o.op_id)+'\\')">수정</button> '
      + '<button class="danger" onclick="delOp(\\''+esc(o.op_id)+'\\')">삭제</button></td></tr>';
  });
  $('opTable').innerHTML = _ops.length ? h : '<tr><td class="mut">운영중 북마크릿 없음 — 위에서 생성하세요.</td></tr>';
  _ops.forEach((o,i) => { const a = $('bm'+i); if(a) a.setAttribute('href', o.bookmarklet); });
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

// --- 교정 콘솔 (액션 타임라인) ----------------------------------------
let _calibOp = '';
let _calibTimer = null;
let _pickActive = false;
let _steps = [];          // 변형 액션 단계 + 마지막 extract
let _lastPicked = '';     // 페이지에서 픽한 셀렉터
let _editIdx = -1;        // 수정 중인 단계 인덱스(-1=추가)
let _editRecipeId = '';   // 불러온 레시피 id(저장 시 갱신)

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
  _pickActive = false; $('pickBtn').textContent = '셀렉터 픽(페이지 클릭)';
  updateStepForm(); renderSteps(); loadRecipes();
  refreshCalib(); stopCalibPoll();
  _calibTimer = setInterval(refreshCalib, 1500);  // 연결/검증 라이브 폴링(어드민 활성 유지)
}
function stopCalibPoll(){ if(_calibTimer){ clearInterval(_calibTimer); _calibTimer = null; } }

// 동작 → 입력칸 설정(순수). show2=둘째칸 표시 여부. (단위테스트 대상)
function stepFormSpec(action){
  if(action==='extract') return {l1:'가져올 목록 셀렉터', p1:'li a[href*="/view/"]', show2:true, l2:'필드(쉼표)', p2:'text,href'};
  if(action==='frame_extract') return {l1:'대상 상세 URL(같은 출처)', p1:'https://site/detail/1', show2:true, l2:'셀렉터', p2:'.headline', show3:true, l3:'필드(쉼표)', p3:'text', show4:true, l4:'대기(ms)', p4:'6000'};
  if(action==='click'||action==='hover') return {l1:'대상 셀렉터', p1:'.more · #btn', show2:false};
  if(action==='scroll') return {l1:'어디까지 (bottom 또는 셀렉터)', p1:'bottom', show2:true, l2:'또는 픽셀(px)', p2:'800'};
  if(action==='swipe') return {l1:'슬라이드 컨테이너 셀렉터', p1:'#rail', show2:true, l2:'횟수', p2:'3'};
  if(action==='wait') return {l1:'기다릴 요소(셀렉터)', p1:'#loaded', show2:true, l2:'또는 밀리초(ms)', p2:'500'};
  if(action==='drag') return {l1:'시작 셀렉터', p1:'.from', show2:true, l2:'끝 셀렉터', p2:'.to'};
  return {l1:'셀렉터', p1:'', show2:false};
}
// 동작 선택에 따라 입력칸 라벨/placeholder/표시를 바꿔 '뭘 넣어야 하는지' 명확히.
function updateStepForm(){
  const s = stepFormSpec($('stAction').value);
  $('stArgLabel').textContent=s.l1; $('stArg').placeholder=s.p1;
  $('stArg2Wrap').style.display=s.show2?'':'none';
  if(s.show2){ $('stArg2Label').textContent=s.l2; $('stArg2').placeholder=s.p2; }
  $('stArg3Wrap').style.display=s.show3?'':'none';
  if(s.show3){ $('stArg3Label').textContent=s.l3; $('stArg3').placeholder=s.p3; }
  $('stArg4Wrap').style.display=s.show4?'':'none';
  if(s.show4){ $('stArg4Label').textContent=s.l4; $('stArg4').placeholder=s.p4; }
}
function buildStep(action, arg, arg2, arg3, arg4){
  if(action==='extract') return {action:'extract', selector:arg, fields:(arg2||'text,href').split(',').map(s=>s.trim()).filter(Boolean)};
  if(action==='frame_extract') return {action:'frame_extract', url:arg, selector:arg2, fields:(arg3||'text').split(',').map(s=>s.trim()).filter(Boolean), wait_ms:parseInt(arg4||'6000',10)};
  if(action==='click' || action==='hover') return {action, selector:arg};
  if(action==='scroll') return arg ? {action:'scroll', to:arg} : {action:'scroll', by:parseInt(arg2||'800',10)};
  if(action==='swipe') return {action:'swipe', selector:arg, direction:'left', times:parseInt(arg2||'3',10)};
  if(action==='wait') return arg ? {action:'wait', until:arg} : {action:'wait', ms:parseInt(arg2||'500',10)};
  if(action==='drag') return {action:'drag', from_sel:arg, to_sel:arg2};
  return {action, selector:arg};
}
function addStep(){
  const action = $('stAction').value;
  const arg = ($('stArg').value || _lastPicked).trim();
  const arg2 = $('stArg2').value.trim();
  const arg3 = $('stArg3').value.trim();
  const arg4 = $('stArg4').value.trim();
  const step = buildStep(action, arg, arg2, arg3, arg4);
  if(_editIdx>=0){ _steps[_editIdx]=step; _editIdx=-1; $('addStepBtn').textContent='단계 추가'; }
  else { _steps.push(step); }
  $('stArg').value=''; $('stArg2').value=''; $('stArg3').value=''; $('stArg4').value='';
  renderSteps();
}
function delStep(i){ _steps.splice(i,1); if(_editIdx===i){_editIdx=-1;$('addStepBtn').textContent='단계 추가';} renderSteps(); }
function moveStep(i,d){ const j=i+d; if(j<0||j>=_steps.length) return; const t=_steps[i]; _steps[i]=_steps[j]; _steps[j]=t; renderSteps(); }
function stepToForm(s){
  $('stAction').value=s.action;
  if(s.action==='extract'){ $('stArg').value=s.selector||''; $('stArg2').value=(s.fields||[]).join(','); }
  else if(s.action==='frame_extract'){ $('stArg').value=s.url||''; $('stArg2').value=s.selector||''; $('stArg3').value=(s.fields||[]).join(','); $('stArg4').value=s.wait_ms!=null?String(s.wait_ms):''; }
  else if(s.action==='scroll'){ $('stArg').value=s.to||''; $('stArg2').value=s.by!=null?String(s.by):''; }
  else if(s.action==='swipe'){ $('stArg').value=s.selector||''; $('stArg2').value=s.times!=null?String(s.times):''; }
  else if(s.action==='wait'){ $('stArg').value=s.until||''; $('stArg2').value=s.ms!=null?String(s.ms):''; }
  else if(s.action==='drag'){ $('stArg').value=s.from_sel||''; $('stArg2').value=s.to_sel||''; }
  else { $('stArg').value=s.selector||''; $('stArg2').value=''; }
}
function editStep(i){ _editIdx=i; stepToForm(_steps[i]); updateStepForm(); $('addStepBtn').textContent='수정 적용 ('+(i+1)+'번)'; }
function renderSteps(){
  let h = '<tr><th>#</th><th>액션</th><th>인자</th><th>순서 · 동작</th></tr>';
  _steps.forEach((s,i)=>{
    const arg = s.selector||s.to||s.until||s.from_sel||'';
    const extra = s.fields ? ('필드['+s.fields.join(',')+']')
      : (s.by!=null?('by '+s.by):(s.ms!=null?(s.ms+'ms'):(s.to_sel?('→'+s.to_sel):(s.times!=null?(s.times+'회'):''))));
    const isEx = s.action==='extract';
    h += '<tr'+(isEx?' style="background:rgba(52,168,83,0.12)"':'')+(_editIdx===i?' style="outline:1px solid var(--accent)"':'')+'>'
      + '<td>'+(i+1)+'</td>'
      + '<td><b>'+esc(s.action)+'</b>'+(isEx?' <span class="tag">추출(목록)</span>':' <span class="mut">변형</span>')+'</td>'
      + '<td><code>'+esc(arg)+'</code> <span class="mut">'+esc(extra)+'</span></td>'
      + '<td>'
      + '<button class="sec" onclick="moveStep('+i+',-1)" title="위로">↑</button> '
      + '<button class="sec" onclick="moveStep('+i+',1)" title="아래로">↓</button> '
      + '<button class="sec" onclick="testStep('+i+')">테스트</button> '
      + '<button class="sec" onclick="editStep('+i+')">수정</button> '
      + '<button class="danger" onclick="delStep('+i+')">삭제</button>'
      + '</td></tr>';
  });
  $('stepTable').innerHTML = _steps.length ? h : '<tr><td class="mut">단계 없음 — 아래에서 추가(변형 액션들 → 마지막에 extract)</td></tr>';
}

async function testStep(i){
  if(!_calibOp) return;
  await jpost('/agent/action?op='+encodeURIComponent(_calibOp), _steps[i]);
}
async function replayAll(){
  if(!_calibOp || !_steps.length){ $('replayMsg').textContent='단계를 먼저 추가하세요.'; return; }
  $('replayMsg').textContent='재생 중...';
  for(const st of _steps){ await jpost('/agent/action?op='+encodeURIComponent(_calibOp), st); await new Promise(r=>setTimeout(r,700)); }
  $('replayMsg').innerHTML='<span class="ok">재생 완료 — 아래 검증/추출 확인</span>';
}

async function refreshCalib(){
  if(!_calibOp) return;
  const s = await jget('/agent/session?op='+encodeURIComponent(_calibOp));
  $('calibConn').textContent = s.connected ? '🟢 연결됨' : '⚪ 연결 안 됨';
  const res = s.last_result;
  // 클릭-픽 결과(셀렉터) 자동 반영
  if(res && res.selector){ _lastPicked = res.selector; $('pickedSel').textContent = '픽: '+res.selector; if(!$('recHost').value && res.host) $('recHost').value = res.host; }
  // 최신 액션 검증 메타
  const lv = (res && res.verify) || (res && res.payload) || {};
  $('calibResMeta').textContent = (res && res.action ? ('['+res.action+'] ') : '') + JSON.stringify(lv);
  // 목록 미리보기는 추출 결과(last_extract)에서 — 다른 액션 검증에 안 덮임
  const ex = s.last_extract;
  const items = ex ? ((ex.verify && ex.verify.sample) || (ex.payload && ex.payload.items) || []) : ((res && res.payload && res.payload.items) || []);
  let h = '<tr><th>field</th><th>value</th></tr>';
  for(const it of (items||[]).slice(0,40)) h += '<tr><td class="mut">'+esc(it.field)+'</td><td>'+esc(it.value)+'</td></tr>';
  $('calibResTable').innerHTML = (items&&items.length) ? h : '<tr><td class="mut">검증: '+esc(JSON.stringify(lv))+'</td></tr>';
}

function openTargetWindow(){ const u = $('calibUrl').value.trim(); if(u) window.open(u, '_blank'); }
async function togglePick(){
  if(!_calibOp) return;
  _pickActive = !_pickActive;
  await jpost('/agent/pick?op='+encodeURIComponent(_calibOp), {on:_pickActive});
  $('pickBtn').textContent = _pickActive ? '픽 중지' : '셀렉터 픽(페이지 클릭)';
}

async function saveRecipe(){
  if(!_calibOp){ return; }
  const name = $('recName').value.trim();
  const host = $('recHost').value.trim();
  if(!name){ $('recMsg').innerHTML='<span class="warn">이름 필요</span>'; return; }
  if(!host){ $('recMsg').innerHTML='<span class="warn">적용 대상 호스트 필요</span>'; return; }
  const extract = _steps.filter(s=>s.action==='extract').pop() || null;
  const steps = _steps.filter(s=>s.action!=='extract');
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
  _editRecipeId = r.recipe_id; _editIdx=-1; $('addStepBtn').textContent='단계 추가';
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
