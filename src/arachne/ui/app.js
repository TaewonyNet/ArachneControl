"use strict";
/// <reference path="./actions.gen.d.ts" />
/// <reference path="./schema.ts" />
/**
 * 관리 UI 앱(화면 동작) — 스크립트 모드. 기능은 서버 API 가 갖고, 여기는 그 API 를 부르고 그린다.
 * index.html 의 인라인 핸들러(onclick="makeOp()")와 e2e 가 전역 함수·변수를 쓰므로 모듈로 감싸지 않는다.
 * 타입 검사는 기본 수준(tsconfig.app.json — 정의 안 된 이름·오타·인자 수). 칸 정의는 schema.ts(엄격).
 */
// DOM 조회. 이 앱은 id 로 찾은 요소의 value·checked 등을 바로 쓴다(요소 종류별 타입 대신 any).
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
// 인라인 핸들러 인자용: JS 문자열 리터럴(JSON) → HTML 속성 이스케이프. 속성 값은 JS 실행 전에
// 엔티티가 디코드되므로 esc()만으로는 '를 막지 못한다(op_id·task_id는 공개 API로 들어오는 값).
const jsq = (s) => esc(JSON.stringify(String(s == null ? '' : s)));
let TOKEN = '';
const urlToken = new URLSearchParams(location.search).get('token');
if (urlToken) {
    TOKEN = urlToken;
    try {
        localStorage.setItem('arachne_admin_token', urlToken);
    }
    catch (e) {
        console.error(e);
    }
    try {
        const newUrl = new URL(location.href);
        newUrl.searchParams.delete('token');
        history.replaceState(null, '', newUrl.pathname + newUrl.search + newUrl.hash);
    }
    catch (e) {
        console.error(e);
    }
}
else {
    try {
        TOKEN = localStorage.getItem('arachne_admin_token') || '';
    }
    catch (e) {
        TOKEN = '';
        console.error(e);
    }
}
// 관리 토큰은 헤더(X-Admin-Token)로만 보낸다 — 주소(?token=)에 실으면 서버 접근 로그·브라우저 기록에 남는다.
function tokHeaders(h) { const o = Object.assign({}, h || {}); if (TOKEN)
    o['X-Admin-Token'] = TOKEN; return o; }
function saveTokenUi() {
    const val = $('token-input').value.trim();
    TOKEN = val;
    try {
        localStorage.setItem('arachne_admin_token', val);
        showToast('토큰 저장됨', true);
    }
    catch (e) {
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
    }
    catch (e) {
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
let _toastTimer = null;
function showToast(msg, ok) {
    const t = $('toast');
    t.textContent = msg;
    t.style.background = ok ? 'var(--ok)' : '#b3261e';
    t.style.opacity = '1';
    if (_toastTimer)
        clearTimeout(_toastTimer);
    _toastTimer = setTimeout(() => { t.style.opacity = '0'; }, 3000);
}
async function jreq(u, opt) {
    try {
        const o = Object.assign({}, opt || {});
        o.headers = tokHeaders(o.headers);
        const r = await fetch(u, o);
        if (!r.ok) {
            showToast('요청 실패 (' + r.status + ') ' + u.split('?')[0], false);
        }
        return await r.json();
    }
    catch (e) {
        showToast('통신 오류: ' + (e.message || e), false);
        throw e;
    }
}
async function jget(u) { return jreq(u); }
async function jpost(u, b) { return jreq(u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) }); }
async function jdel(u) { return jreq(u, { method: 'DELETE' }); }
const LOADERS = { home: loadOverview, bm: loadOps, calib: initCalib, site: loadTargets, data: loadData, log: loadLogs };
function showTab(name) {
    for (const t of document.querySelectorAll('.tab'))
        t.classList.remove('on');
    for (const b of document.querySelectorAll('nav button'))
        b.classList.remove('on');
    $('tab-' + name).classList.add('on');
    $('nav-' + name).classList.add('on');
    if (name !== 'calib')
        stopCalibPoll(); // 교정 탭 벗어나면 폴링 중지
    (LOADERS[name] || function () { })();
}
async function loadOverview() {
    try {
        const [s, ops, tg, cols] = await Promise.all([
            jget('/status'), jget('/agent/operators'), jget('/agent/targets'), jget('/api/v1/collections?limit=500')
        ]);
        $('ver').textContent = 'v' + (s.version || '?');
        $('sOps').textContent = ops.operators.length;
        $('sSites').textContent = tg.targets.length;
        // 첫 방문(북마크릿 0) → 단일 CTA로 유도
        $('homeCta').innerHTML = (ops.operators.length === 0)
            ? '<div class="card" style="border-color:var(--accent)"><h2>시작하기</h2><p class="d">아직 북마크릿이 없습니다. 하나 만들어 북마크 바에 등록하면 됩니다.</p><button class="btn" onclick="showTab(\'bm\')">➕ 첫 북마크릿 만들기</button></div>'
            : '';
        $('sCols').textContent = cols.count;
        $('sProc').textContent = (s.stored || 0) + ' / ' + (s.received || 0);
        $('sErr').textContent = s.errors || 0;
        const tunnelBadge = {
            pending: '<span class="badge warn">연결 중… ⏳</span>',
            connected: `<span class="badge ok">🟢 ${esc(s.base_url || '')}</span>`,
            static: `<span class="badge ok">🟢 ${esc(s.base_url || '')} (지정)</span>`,
            disabled: '<span class="badge muted">⚪ 로컬 전용</span>',
            missing: '<span class="badge warn">🟡 cloudflared 없음</span>',
            timeout: '<span class="badge warn">🟡 터널 연결 실패</span>',
        }[s.tunnel_mode] || '<span class="badge muted">알 수 없음</span>';
        $('tunnelStatus').innerHTML = tunnelBadge;
        if (s.tunnel_mode === 'pending') {
            setTimeout(loadOverview, 5000);
        }
    }
    catch (e) { }
}
let _ops = [];
async function makeOp() {
    const label = $('opLabel').value.trim();
    const res = await jpost('/agent/operators', { label: label || null });
    const a = document.createElement('a');
    a.className = 'bm';
    a.textContent = '🕷 Arachne 수집';
    a.setAttribute('href', res.bookmarklet);
    a.onclick = (e) => e.preventDefault();
    const ai = document.createElement('a');
    ai.className = 'bm';
    ai.textContent = '🕷 Arachne 수집(CSP 우회형)';
    ai.setAttribute('href', res.bookmarklet_inline);
    ai.onclick = (e) => e.preventDefault();
    const box = $('opResult');
    box.innerHTML = '<p>op_id: <code>' + esc(res.op_id) + '</code> <span class="mut">— 아래 버튼을 북마크 바로 드래그</span></p>'
        + '<p class="mut" style="font-size:12px">일반형이 안 뜨는 사이트(script-src가 외부 스크립트를 막는 곳)는 CSP 우회형을 대신 씁니다 — 로더가 통째로 박혀 무거운 대신 어디서든 뜸. D-csp-script-src 참고.</p>';
    box.appendChild(a);
    box.appendChild(ai);
    loadOps();
}
async function loadOps() {
    const res = await jget('/agent/operators');
    _ops = res.operators;
    let h = '<tr><th>라벨</th><th>수집</th><th>마지막 활동</th><th>북마크릿</th><th>CSP우회형</th><th>관리</th></tr>';
    _ops.forEach((o, i) => {
        h += '<tr><td>' + esc(o.label || '(이름없음)') + '<div class="mut" style="font-size:11px"><code title="' + esc(o.op_id) + '">' + esc(o.op_id.slice(0, 14)) + '…</code></div></td>'
            + '<td>' + o.collection_count + '</td><td class="mut">' + esc((o.last_seen || '').slice(0, 19)) + '</td>'
            + '<td><a class="bm" id="bm' + i + '" href="#" onclick="return false">🕷 드래그</a></td>'
            + '<td><a class="bm" id="bmi' + i + '" href="#" onclick="return false">🕷 드래그</a></td>'
            + '<td><button class="btn" onclick="openCalib(' + jsq(o.op_id) + ')">교정</button> '
            + '<button class="sec" onclick="renameOp(' + jsq(o.op_id) + ')">수정</button> '
            + '<button class="danger" onclick="delOp(' + jsq(o.op_id) + ')">삭제</button></td></tr>';
    });
    $('opTable').innerHTML = _ops.length ? h : '<tr><td class="mut">운영중 북마크릿 없음 — 위에서 생성하세요.</td></tr>';
    _ops.forEach((o, i) => {
        const a = $('bm' + i);
        if (a)
            a.setAttribute('href', o.bookmarklet);
        const ai = $('bmi' + i);
        if (ai)
            ai.setAttribute('href', o.bookmarklet_inline);
    });
}
async function renameOp(op) {
    const cur = (_ops.find(x => x.op_id === op) || {}).label || '';
    const v = prompt('북마크릿 라벨', cur);
    if (v === null)
        return;
    await jreq('/agent/operators/' + encodeURIComponent(op), { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ label: v }) });
    showToast('라벨 수정됨', true);
    loadOps();
}
async function delOp(op) {
    await jdel('/agent/operators/' + encodeURIComponent(op));
    showToast('북마크릿 삭제됨', true);
    loadOps();
}
let _targets = [];
async function addTarget() {
    const host = $('tHost').value.trim(), selector = $('tSel').value.trim();
    const fields = $('tFields').value.split(',').map(s => s.trim()).filter(Boolean);
    if (!host || !selector) {
        $('tResult').innerHTML = '<span class="warn">호스트·셀렉터는 필수입니다.</span>';
        return;
    }
    await jpost('/agent/targets', { host, selector, fields });
    $('tResult').innerHTML = '<span class="ok">저장됨: ' + esc(host) + '</span>';
    clearSiteForm();
    loadTargets();
}
function clearSiteForm() { $('tHost').value = ''; $('tSel').value = ''; $('tFields').value = 'text,href'; $('siteFormTitle').textContent = '사이트 추가'; }
function editTarget(host) {
    const t = _targets.find(x => x.host === host);
    if (!t)
        return;
    $('tHost').value = t.host;
    $('tSel').value = t.selector;
    $('tFields').value = (t.fields || []).join(',');
    $('siteFormTitle').textContent = '사이트 수정: ' + host;
    window.scrollTo(0, 0);
}
async function delTarget(host) {
    await jdel('/agent/targets/' + encodeURIComponent(host));
    loadTargets();
}
async function loadTargets() {
    const res = await jget('/agent/targets');
    _targets = res.targets;
    let h = '<tr><th>호스트</th><th>셀렉터</th><th>필드</th><th>등록</th><th></th></tr>';
    for (const t of _targets) {
        h += '<tr><td>' + esc(t.host) + '</td><td><code>' + esc(t.selector) + '</code></td><td>' + esc((t.fields || []).join(', '))
            + '</td><td class="mut">' + esc(t.created_at) + '</td><td>'
            + '<button class="sec" onclick="editTarget(' + jsq(t.host) + ')">수정</button> '
            + '<button class="danger" onclick="delTarget(' + jsq(t.host) + ')">삭제</button></td></tr>';
    }
    $('tTable').innerHTML = _targets.length ? h : '<tr><td class="mut">등록된 사이트 없음</td></tr>';
}
function dataFilterQuery() {
    const op = $('cOp').value.trim(), target = $('cTarget').value.trim();
    return (op ? '&op=' + encodeURIComponent(op) : '') + (target ? '&target=' + encodeURIComponent(target) : '');
}
function recordsTable(recs, total) {
    if (!recs.length)
        return '<p class="mut">값 없음</p>';
    const cols = [];
    recs.forEach(function (r) { Object.keys(r).forEach(function (k) { if (cols.indexOf(k) < 0)
        cols.push(k); }); });
    let h = '<table class="recs"><tr>' + cols.map(function (c) { return '<th>' + esc(c) + '</th>'; }).join('') + '</tr>';
    recs.forEach(function (r) {
        h += '<tr>' + cols.map(function (c) { const v = r[c]; return '<td>' + esc(v == null ? '' : String(v)) + '</td>'; }).join('') + '</tr>';
    });
    h += '</table>';
    if (total > recs.length)
        h += '<p class="mut">앞 ' + recs.length + '개만 표시 — 전부는 ⬇ CSV/JSON</p>';
    return h;
}
async function loadData() {
    const res = await jget('/api/v1/collections?limit=50' + dataFilterQuery());
    let h = '<tr><th>시각</th><th>사이트</th><th>출처</th><th>상태</th><th>수집 내용</th><th></th></tr>';
    for (const c of res.collections) {
        const recs = c.records || [];
        const fields = recs.length ? Object.keys(recs[0]).join(', ') : '';
        const summary = (c.record_count || 0) + '개' + (fields ? ' · ' + fields : '');
        const cell = '<details><summary style="cursor:pointer">' + esc(summary) + '</summary>' + recordsTable(recs, c.record_count || 0) + '</details>';
        const src = c.source === 'extract' ? '추출' : '사이트 등록';
        h += '<tr><td class="mut">' + esc((c.received_at || '').slice(0, 19)) + '</td>'
            + '<td title="site_id: ' + esc(c.site_id || '-') + '">' + esc(c.target) + '</td>'
            + '<td>' + src + '</td>'
            + '<td>' + (c.status === 'stored' ? '<span class="ok">완료</span>' : esc(c.status)) + '</td>'
            + '<td>' + cell + '</td>'
            + '<td><button class="danger" onclick="delData(' + jsq(c.task_id) + ',' + jsq(c.stage) + ')">삭제</button></td></tr>';
    }
    $('cTable').innerHTML = res.collections.length ? h
        : '<tr><td class="mut">데이터 없음 — 사이트 탭에 셀렉터를 등록하고 그 사이트에서 북마크릿을 누르거나, 교정 탭에서 추출을 실행하세요.</td></tr>';
}
// 내려받기: 토큰은 헤더로 보내고(주소에 안 남게) 받은 파일을 object URL 로 저장시킨다.
async function exportData(fmt) {
    try {
        const r = await fetch('/api/v1/collections/export?format=' + fmt + dataFilterQuery(), { headers: tokHeaders() });
        if (!r.ok) {
            showToast('내보내기 실패 (' + r.status + ')', false);
            return;
        }
        const name = ((r.headers.get('content-disposition') || '').match(/filename="([^"]+)"/) || [])[1] || ('arachne.' + fmt);
        const url = URL.createObjectURL(await r.blob());
        const a = document.createElement('a');
        a.href = url;
        a.download = name;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    }
    catch (e) {
        showToast('내보내기 오류: ' + (e.message || e), false);
    }
}
async function delData(taskId, stage) {
    await jdel('/api/v1/collections?task_id=' + encodeURIComponent(taskId) + '&stage=' + encodeURIComponent(stage));
    showToast('데이터 삭제됨', true);
    loadData();
}
async function loadLogs() {
    const res = await jget('/admin/logs?limit=100');
    $('logMeta').textContent = res.count + '건';
    $('logPre').textContent = res.logs.map(l => '[' + l.time + '] ' + l.level + ' ' + l.message).join('\n') || '(로그 없음)';
}
// =======================================================================
// 교정 콘솔 (액션 타임라인) — 표준화된 필드 스키마(ACTION_SCHEMA) 기반
// -----------------------------------------------------------------------
// 이전엔 액션별로 서로 다른 의미를 갖는 범용 입력칸(arg/arg2/arg3/arg4)을
// stepFormSpec()/buildStep()/stepToForm() 세 함수에 각각 손으로 분기해뒀다.
// 이제는 액션 하나 = 스키마 엔트리 하나(필드 정의 + payload 왕복 변환)로
// 합쳐, 폼 렌더링·payload 생성·기존 값 복원이 항상 같은 소스에서 나온다.
// =======================================================================
// ---- 필드 위젯 렌더링(순수 DOM, innerHTML 문자열이 아님 — 칩/세그먼트가 실제 이벤트를 가져야 해서) ----
function renderOneField(container, field, value, onChange) {
    // 칸 묶음에 입력 요소(_input)를 붙여 둔다(픽 결과를 넣을 곳).
    const wrap = document.createElement('div');
    wrap.className = 'f f-' + field.type;
    wrap.dataset.key = field.key;
    const label = document.createElement('label');
    label.textContent = field.label + (field.required ? ' *' : '');
    wrap.appendChild(label);
    if (field.type === 'selector') {
        const row = document.createElement('div');
        row.className = 'selector-wrap';
        const input = document.createElement('input');
        input.placeholder = field.placeholder || '';
        input.value = value || '';
        input.addEventListener('input', function () { onChange(input.value); });
        const pickBtn = document.createElement('button');
        pickBtn.type = 'button';
        pickBtn.className = 'pickfield-btn';
        pickBtn.textContent = '🎯 픽';
        pickBtn.title = '대상 페이지에서 요소를 클릭해 이 칸에 채우기';
        pickBtn.addEventListener('click', function () { armPickFor(wrap, input, pickBtn); });
        row.appendChild(input);
        row.appendChild(pickBtn);
        wrap.appendChild(row);
        wrap._input = input;
    }
    else if (field.type === 'text') {
        const input = document.createElement('input');
        input.placeholder = field.placeholder || '';
        input.value = value || '';
        input.addEventListener('input', function () { onChange(input.value); });
        wrap.appendChild(input);
        wrap._input = input;
    }
    else if (field.type === 'number') {
        const input = document.createElement('input');
        input.type = 'number';
        input.placeholder = field.placeholder || '';
        input.value = value != null && value !== '' ? value : '';
        input.addEventListener('input', function () { onChange(input.value); });
        wrap.appendChild(input);
        wrap._input = input;
    }
    else if (field.type === 'urllist') {
        const ta = document.createElement('textarea');
        ta.placeholder = field.placeholder || '';
        ta.value = Array.isArray(value) ? value.join('\n') : (value || '');
        ta.addEventListener('input', function () {
            onChange(ta.value.split('\n').map(function (s) { return s.trim(); }).filter(Boolean));
        });
        wrap.appendChild(ta);
        wrap._input = ta;
    }
    else if (field.type === 'textarea') {
        const ta = document.createElement('textarea');
        ta.placeholder = field.placeholder || '';
        ta.value = value || '';
        ta.addEventListener('input', function () { onChange(ta.value); });
        wrap.appendChild(ta);
        wrap._input = ta;
    }
    else if (field.type === 'checkbox') {
        const row = document.createElement('label');
        row.className = 'checkbox-row';
        const cb = document.createElement('input');
        cb.type = 'checkbox';
        cb.checked = !!value;
        cb.addEventListener('change', function () { onChange(cb.checked); });
        row.appendChild(cb);
        row.appendChild(document.createTextNode(field.hint || ''));
        wrap.appendChild(row);
        wrap._input = cb;
    }
    else if (field.type === 'tags') {
        const box = document.createElement('div');
        box.className = 'tags-input';
        let tags = Array.isArray(value) ? value.slice() : [];
        function redraw() {
            box.innerHTML = '';
            tags.forEach(function (t, ti) {
                const chip = document.createElement('span');
                chip.className = 'chip';
                chip.appendChild(document.createTextNode(t));
                const x = document.createElement('span');
                x.className = 'x';
                x.textContent = '✕';
                x.addEventListener('click', function () { tags.splice(ti, 1); redraw(); onChange(tags.slice()); });
                chip.appendChild(x);
                box.appendChild(chip);
            });
            const input = document.createElement('input');
            input.placeholder = tags.length ? '' : (field.placeholder || '입력 후 Enter');
            input.addEventListener('keydown', function (e) {
                if ((e.key === 'Enter' || e.key === ',') && input.value.trim()) {
                    e.preventDefault();
                    tags.push(input.value.trim().replace(/,$/, ''));
                    input.value = '';
                    redraw();
                    onChange(tags.slice());
                }
                else if (e.key === 'Backspace' && !input.value && tags.length) {
                    tags.pop();
                    redraw();
                    onChange(tags.slice());
                }
            });
            box.appendChild(input);
        }
        redraw();
        wrap.appendChild(box);
    }
    else if (field.type === 'enum') {
        const seg = document.createElement('div');
        seg.className = 'seg';
        field.options.forEach(function (opt) {
            const b = document.createElement('button');
            b.type = 'button';
            b.textContent = opt.l;
            if (opt.v === value)
                b.classList.add('on');
            b.addEventListener('click', function () {
                seg.querySelectorAll('button').forEach(function (x) { x.classList.remove('on'); });
                b.classList.add('on');
                onChange(opt.v);
            });
            seg.appendChild(b);
        });
        wrap.appendChild(seg);
    }
    container.appendChild(wrap);
    return wrap;
}
// action + 현재 values → container를 채운다. onChange(key,val)로 상위에 값 변경을 알린다.
function renderActionFields(container, action, values, onFieldChange) {
    container.innerHTML = '';
    const schema = ACTION_SCHEMA[action];
    if (!schema)
        return;
    schema.fields.forEach(function (f) {
        if (f.type === 'dynamic') {
            const mode = values[f.dependsOn];
            const variant = f.variants[mode];
            if (!variant)
                return; // ex) scroll의 'bottom' 모드는 값 입력칸 자체가 없음
            renderOneField(container, Object.assign({ key: f.key }, variant), values[f.key], function (v) {
                onFieldChange(f.key, v);
            });
        }
        else {
            renderOneField(container, f, values[f.key], function (v) {
                onFieldChange(f.key, v);
                if (f.type === 'enum' && ACTION_SCHEMA[action].fields.some(function (x) { return x.dependsOn === f.key; })) {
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
let _pickTargetWrap = null; // 현재 무장된 필드의 wrap div
let _pickTargetInput = null;
let _pickTargetBtn = null;
async function armPickFor(wrap, input, btn) {
    if (_pickTargetBtn)
        _pickTargetBtn.classList.remove('on');
    _pickTargetWrap = wrap;
    _pickTargetInput = input;
    _pickTargetBtn = btn;
    btn.classList.add('on');
    if (!_pickActive) {
        await togglePick();
    }
    showToast('🎯 대상 페이지에서 요소를 클릭하세요 → 이 칸에 자동으로 채워집니다', true);
}
// =======================================================================
// 새 단계 추가 패널
// =======================================================================
let _calibOp = '';
let _calibTimer = null;
let _steps = []; // 변형 액션 단계 + 마지막 extract
let _lastPicked = ''; // 페이지에서 픽한 셀렉터(중복 토스트 방지용 비교)
let _editIdx = -1; // 인라인 수정 중인 단계 인덱스(-1=없음)
let _editRecipeId = ''; // 불러온 레시피 id(저장 시 갱신)
let _addValues = {}; // 새 단계 추가 폼의 현재 값
let _targetWin = null; // "새 탭에서 열기"로 연 대상 탭 참조
let _calibConnected = false;
function openCalib(op) { _calibOp = op; _steps = []; _editIdx = -1; _editRecipeId = ''; try {
    localStorage.setItem('arachne_calib_op', op);
}
catch (e) { } showTab('calib'); }
function selectCalibOp() { const v = $('calibOpSel').value; if (v)
    openCalib(v); }
async function loadCalibOps() {
    const res = await jget('/agent/operators');
    const sel = $('calibOpSel');
    sel.innerHTML = '';
    for (const o of (res.operators || [])) {
        const opt = document.createElement('option');
        opt.value = o.op_id;
        opt.textContent = (o.label ? o.label + ' · ' : '') + o.op_id + ' (수집 ' + o.collection_count + ')';
        if (o.op_id === _calibOp)
            opt.selected = true;
        sel.appendChild(opt);
    }
}
function initCalib() {
    // 새로고침 등으로 op가 비면 localStorage에서 복원
    if (!_calibOp) {
        try {
            _calibOp = localStorage.getItem('arachne_calib_op') || '';
        }
        catch (e) { }
    }
    loadCalibOps();
    if (!_calibOp) {
        $('calibOpLabel').innerHTML = '위에서 <b>교정할 북마크릿(op)</b>을 선택하거나, 북마크릿 탭에서 "교정"을 누르세요.';
        return;
    }
    $('calibOpLabel').innerHTML = '대상 op: <code>' + esc(_calibOp) + '</code> — 대상 페이지에서 <b>이 op의 북마크릿</b>을 클릭하세요. (다르면 위에서 op 변경)';
    _pickActive = false;
    renderAddFields();
    renderSteps();
    loadRecipes();
    renderGuideBookmarklets();
    refreshCalib();
    stopCalibPoll();
    _calibTimer = setInterval(refreshCalib, 1500); // 연결/검증 라이브 폴링(어드민 활성 유지)
}
function stopCalibPoll() { if (_calibTimer) {
    clearInterval(_calibTimer);
    _calibTimer = null;
} }
function renderAddFields() {
    const action = $('stAction').value;
    _addValues = defaultValuesFor(action);
    renderActionFields($('addFieldsContainer'), action, _addValues, function (key, val) { _addValues[key] = val; });
}
function addStep() {
    const action = $('stAction').value;
    const schema = ACTION_SCHEMA[action];
    const missing = schema.fields.filter(function (f) {
        return f.required && !(_addValues[f.key] && (!Array.isArray(_addValues[f.key]) || _addValues[f.key].length));
    });
    if (missing.length) {
        showToast('필수 항목을 채워주세요: ' + missing.map(function (f) { return f.label; }).join(', '), false);
        return;
    }
    const step = schema.toPayload(_addValues);
    _steps.push(step);
    renderAddFields(); // 폼을 기본값으로 리셋(같은 액션을 연달아 추가하기 쉽게 액션 선택은 유지)
    renderSteps();
    showToast('단계 추가됨: ' + action, true);
}
function addPreset(idx) {
    const presets = [
        [{ action: 'scroll', to: 'bottom' }, { action: 'extract', selector: '', fields: ['text', 'href'] }],
        [{ action: 'click', selector: '' }, { action: 'wait', ms: 500 }, { action: 'extract', selector: '', fields: ['text', 'href'] }],
        [{ action: 'frame_extract', url: '', selector: '', fields: ['text'], wait_ms: 6000 }],
    ];
    const chosen = presets[idx];
    if (!chosen)
        return;
    chosen.forEach(function (s) { _steps.push(Object.assign({}, s)); });
    renderSteps();
    showToast('프리셋 추가됨 — 빈 셀렉터/URL 칸을 채워주세요', true);
}
function delStep(i) { _steps.splice(i, 1); if (_editIdx === i) {
    _editIdx = -1;
}
else if (_editIdx > i) {
    _editIdx--;
} renderSteps(); }
function dupStep(i) { _steps.splice(i + 1, 0, JSON.parse(JSON.stringify(_steps[i]))); renderSteps(); }
function moveStep(i, d) { const j = i + d; if (j < 0 || j >= _steps.length)
    return; const t = _steps[i]; _steps[i] = _steps[j]; _steps[j] = t; if (_editIdx === i)
    _editIdx = j;
else if (_editIdx === j)
    _editIdx = i; renderSteps(); }
function editStep(i) { _editIdx = (_editIdx === i) ? -1 : i; renderSteps(); }
function cancelEdit() { _editIdx = -1; renderSteps(); }
function saveEdit(i) {
    const action = _steps[i].action;
    const schema = ACTION_SCHEMA[action];
    const row = document.querySelector('.edit-panel-row[data-editing="' + i + '"] .field-grid'); // _values: 칸 값
    if (!row || !row._values) {
        _editIdx = -1;
        renderSteps();
        return;
    }
    const missing = schema.fields.filter(function (f) {
        return f.required && !(row._values[f.key] && (!Array.isArray(row._values[f.key]) || row._values[f.key].length));
    });
    if (missing.length) {
        showToast('필수 항목을 채워주세요: ' + missing.map(function (f) { return f.label; }).join(', '), false);
        return;
    }
    _steps[i] = schema.toPayload(row._values);
    _editIdx = -1;
    renderSteps();
    showToast('단계 수정됨', true);
}
// ---- 드래그 재정렬 ----
let _dragFrom = -1;
function onRowDragStart(i, ev) { _dragFrom = i; ev.currentTarget.classList.add('dragging'); }
function onRowDragEnd(ev) { ev.currentTarget.classList.remove('dragging'); }
function onRowDragOver(ev) { ev.preventDefault(); }
function onRowDrop(i) {
    if (_dragFrom < 0 || _dragFrom === i)
        return;
    const item = _steps.splice(_dragFrom, 1)[0];
    _steps.splice(i, 0, item);
    if (_editIdx === _dragFrom)
        _editIdx = i;
    _dragFrom = -1;
    renderSteps();
}
function renderSteps() {
    const tbl = $('stepTable');
    let h = '<tr><th>#</th><th>액션</th><th>인자</th><th>순서 · 동작</th></tr>';
    _steps.forEach((s, i) => {
        const schema = ACTION_SCHEMA[s.action] || { category: 'transform', summary: function () { return ''; } };
        const isEx = schema.category === 'extract';
        const arg = stepArgSummary(s);
        // primary(선택자/URL 등)와 summary가 같은 내용을 가리키면(예: scroll by px) 중복 표시하지 않는다.
        const detail = schema.summary(s);
        const showDetail = detail && detail !== arg.text;
        h += '<tr draggable="true" ondragstart="onRowDragStart(' + i + ',event)" ondragend="onRowDragEnd(event)" '
            + 'ondragover="onRowDragOver(event)" ondrop="onRowDrop(' + i + ')"'
            + (isEx ? ' style="background:rgba(52,168,83,0.12)"' : '') + (_editIdx === i ? ' class="editing-row"' : '') + '>'
            + '<td><span class="drag-handle" title="드래그로 순서 변경">⠿</span>' + (i + 1) + '</td>'
            + '<td><b>' + esc(s.action) + '</b>' + (isEx ? ' <span class="tag">추출(목록)</span>' : ' <span class="mut">변형</span>') + '</td>'
            + '<td><code' + (arg.warn ? ' style="color:var(--warn)"' : '') + '>' + esc(arg.text) + '</code>'
            + (showDetail ? ' <span class="mut">' + esc(detail) + '</span>' : '') + '</td>'
            + '<td>'
            + '<button class="sec" onclick="moveStep(' + i + ',-1)" title="위로">↑</button> '
            + '<button class="sec" onclick="moveStep(' + i + ',1)" title="아래로">↓</button> '
            + '<button class="sec" onclick="testStep(' + i + ')">테스트</button> '
            + '<button class="sec" onclick="editStep(' + i + ')">' + (_editIdx === i ? '닫기' : '수정') + '</button> '
            + '<button class="sec" onclick="dupStep(' + i + ')" title="복제">⎘</button> '
            + '<button class="danger" onclick="delStep(' + i + ')">삭제</button>'
            + '</td></tr>';
        if (_editIdx === i) {
            h += '<tr class="edit-panel-row" data-editing="' + i + '"><td colspan="4">'
                + '<div class="field-grid" id="editFields' + i + '"></div>'
                + '<div class="edit-panel-actions">'
                + '<button class="btn" onclick="saveEdit(' + i + ')">저장</button>'
                + '<button class="ghost" onclick="cancelEdit()">취소</button>'
                + '</div></td></tr>';
        }
    });
    tbl.innerHTML = _steps.length ? h : '<tr><td class="mut">단계 없음 — 아래 "빠른 시작" 또는 폼에서 추가(변형 액션들 → 마지막에 extract)</td></tr>';
    if (_editIdx >= 0) {
        const s = _steps[_editIdx];
        const schema = ACTION_SCHEMA[s.action];
        const values = schema.fromPayload(s);
        const container = $('editFields' + _editIdx);
        if (container) {
            container._values = values;
            renderActionFields(container, s.action, values, function (key, val) { container._values[key] = val; });
        }
    }
}
async function testStep(i) {
    if (!_calibOp)
        return;
    await stopPick();
    await jpost('/agent/action?op=' + encodeURIComponent(_calibOp), _steps[i]);
    const schema = ACTION_SCHEMA[_steps[i].action];
    if (schema && schema.category === 'extract') {
        showHighlightHint();
    }
}
async function replayAll() {
    if (!_calibOp || !_steps.length) {
        $('replayMsg').textContent = '단계를 먼저 추가하세요.';
        return;
    }
    await stopPick();
    $('replayMsg').textContent = '재생 중...';
    // 서버가 단계 전체를 검증한 뒤 한 번에 넣는다(MCP run_recipe 와 같은 검증). 로더가 순서대로 실행.
    const r = await jpost('/agent/replay?op=' + encodeURIComponent(_calibOp), { steps: _steps });
    if (!r || !r.queued) {
        $('replayMsg').textContent = '재생 실패: ' + ((r && r.detail) || '알 수 없음');
        return;
    }
    $('replayMsg').innerHTML = '<span class="ok">재생 시작(' + r.queued + '단계) — 아래 검증/추출 확인</span>';
    if (_steps.some(function (s) { const sc = ACTION_SCHEMA[s.action]; return sc && sc.category === 'extract'; })) {
        showHighlightHint();
    }
}
function showHighlightHint() {
    $('highlightHintMsg').textContent = '🟢 대상 페이지에서 결과가 초록으로 표시됩니다.'
        + (_targetWin && !_targetWin.closed ? '' : ' (대상 창이 닫혀있다면 다시 여세요)');
    $('highlightHint').style.display = 'flex';
}
async function refreshCalib() {
    if (!_calibOp)
        return;
    const s = await jget('/agent/session?op=' + encodeURIComponent(_calibOp));
    $('calibConn').textContent = s.connected ? '🟢 연결됨' : '⚪ 연결 안 됨';
    _calibConnected = !!s.connected;
    $('connectGuide').classList.toggle('done', _calibConnected);
    $('mobileBtn').disabled = !_calibConnected;
    const res = s.last_result;
    // 클릭-픽 결과(셀렉터) 자동 반영 — 무장된 필드가 있으면 거기로, 없으면 안내만.
    if (res && res.selector && res.selector !== _lastPicked) {
        _lastPicked = res.selector;
        $('pickedSel').textContent = '최근 픽: ' + res.selector;
        if (_pickTargetInput) {
            _pickTargetInput.value = res.selector;
            _pickTargetInput.dispatchEvent(new Event('input'));
        }
        if (!$('recHost').value && res.host)
            $('recHost').value = res.host;
        showToast('🎯 셀렉터 캡처됨: ' + res.selector, true);
        if (_pickTargetBtn) {
            _pickTargetBtn.classList.remove('on');
            _pickTargetBtn = null;
            _pickTargetWrap = null;
            _pickTargetInput = null;
        }
        // 캡처가 끝나면 대상 페이지의 픽 모드도 끈다 — 켜 둔 채면 이후 테스트·전체 재생의
        // click 액션을 픽 핸들러가 가로채 실제로 눌리지 않는다(튜토리얼 실주행에서 재현).
        await stopPick();
    }
    // 최신 액션 검증 메타
    const lv = (res && res.verify) || (res && res.payload) || {};
    $('calibResMeta').textContent = (res && res.action ? ('[' + res.action + '] ') : '') + JSON.stringify(lv);
    // 목록 미리보기는 추출 결과(last_extract)에서 — 다른 액션 검증에 안 덮임
    const ex = s.last_extract;
    const items = ex ? ((ex.verify && ex.verify.sample) || (ex.payload && ex.payload.items) || []) : ((res && res.payload && res.payload.items) || []);
    let h = '<tr><th>field</th><th>value</th></tr>';
    for (const it of (items || []).slice(0, 40))
        h += '<tr><td class="mut">' + esc(it.field) + '</td><td>' + esc(it.value) + '</td></tr>';
    $('calibResTable').innerHTML = (items && items.length) ? h : '<tr><td class="mut">검증: ' + esc(JSON.stringify(lv)) + '</td></tr>';
    renderBlobResult(res);
}
// fetch_image 결과(바이너리 업로드 — img src를 통해 받은 것이면 이미지가 아니어도 됨) 렌더.
// 청크 경로(blob-chunk.json)는 verify.size가 없을 수 있어 있을 때만 표시.
function renderBlobResult(res) {
    const card = $('blobResultCard'), body = $('blobResultBody');
    const v = res && res.action === 'fetch_image' ? (res.verify || {}) : null;
    if (!v || !v.ok || !v.blob_id) {
        card.style.display = 'none';
        return;
    }
    card.style.display = '';
    const ct = v.content_type || 'application/octet-stream';
    const sizeText = typeof v.size === 'number' ? (Math.round(v.size / 1024) + ' KB') : '(크기 미상 — 청크 업로드 경로)';
    body.innerHTML = '<p class="mut">blob_id: <code>' + esc(v.blob_id) + '</code> · content-type: <code>' + esc(ct) + '</code> · ' + sizeText + '</p>'
        + '<p class="mut">불러오는 중…</p>';
    // 토큰을 헤더로 받아 object URL 로 보여 준다(다운로드 링크·미리보기 주소에 토큰이 남지 않게).
    const src = '/agent/blob/' + encodeURIComponent(v.blob_id) + '?op=' + encodeURIComponent(_calibOp);
    fetch(src, { headers: tokHeaders() }).then(function (r) {
        if (!r.ok)
            throw new Error('HTTP ' + r.status);
        return r.blob();
    }).then(function (b) {
        if (_blobUrl)
            URL.revokeObjectURL(_blobUrl);
        _blobUrl = URL.createObjectURL(b);
        let h = '<p class="mut">blob_id: <code>' + esc(v.blob_id) + '</code> · content-type: <code>' + esc(ct) + '</code> · ' + sizeText + '</p>'
            + '<p><a class="btn" id="blobDownload" href="' + _blobUrl + '" download="' + esc(v.blob_id) + '">⬇ 다운로드</a></p>';
        if (ct.indexOf('image/') === 0) {
            h += '<img id="blobPreview" src="' + _blobUrl + '" style="max-width:100%;max-height:360px;border:1px solid var(--line);border-radius:6px" alt="fetch_image 결과 미리보기">';
        }
        body.innerHTML = h;
    }).catch(function (e) {
        body.innerHTML = '<p class="mut">바이너리를 불러오지 못함: ' + esc(String(e.message || e)) + '</p>';
    });
}
let _blobUrl = null;
// 튜토리얼 샘플 상점 주소 — 관리 화면과 "다른 사이트(출처)"가 되도록 호스트를 바꿔 쓴다
// (127.0.0.1 ↔ localhost). 공개 URL(터널 등)로 접속 중이면 같은 호스트 그대로.
function sampleShopUrl() {
    const h = location.hostname === '127.0.0.1' ? 'localhost'
        : (location.hostname === 'localhost' ? '127.0.0.1' : location.hostname);
    return location.protocol + '//' + h + (location.port ? ':' + location.port : '') + '/tutorial/shop.html';
}
function openTargetWindow() {
    let u = $('calibUrl').value.trim();
    if (!u) {
        u = sampleShopUrl();
        $('calibUrl').value = u;
        showToast('주소가 비어 있어 튜토리얼 샘플 상점을 엽니다', true);
    }
    // 창 크기 지정 없이 이름만 줘서 "일반 탭"으로 연다 — 팝업 창에는 북마크바가 없어 북마크릿을
    // 누를 수 없다(연결 불가). 같은 이름이라 다시 누르면 그 탭을 재사용(탭 난립 방지).
    _targetWin = window.open(u, 'arachne_target');
    if (_targetWin) {
        try {
            _targetWin.focus();
        }
        catch (e) { }
    }
    if (!_calibConnected) {
        flashGuide();
    }
}
function focusTargetWindow() {
    if (!_calibConnected) {
        flashGuide();
        showToast('아직 연결 전입니다 — 대상 탭에서 북마크릿을 눌러 연결하세요(아래 안내)', false);
    }
    if (_targetWin && !_targetWin.closed) {
        try {
            _targetWin.focus();
        }
        catch (e) { }
    }
    else if (_calibConnected) {
        showToast('이 화면에서 연 탭이 아닙니다 — 연결된 탭으로 직접 이동하세요', false);
    }
    else {
        openTargetWindow();
    } // 아직 연 탭이 없으면 바로 연다(주소가 비면 샘플 상점)
}
function flashGuide() {
    const g = $('connectGuide');
    g.classList.remove('done', 'flash');
    void g.offsetWidth;
    g.classList.add('flash');
    g.scrollIntoView({ block: 'nearest' });
}
async function openMobileView() {
    if (!_calibOp || !_calibConnected) {
        flashGuide();
        showToast('먼저 대상 탭을 연결(🟢)하세요', false);
        return;
    }
    const [w, h] = $('mobileSize').value.split('x').map(Number);
    await stopPick();
    await jpost('/agent/mobile?op=' + encodeURIComponent(_calibOp), { width: w, height: h });
    showToast('📱 대상 탭에 뜬 파란 버튼을 클릭하세요 — 그 크기의 창이 열리고 연결이 넘어갑니다', true);
    if (_targetWin && !_targetWin.closed) {
        try {
            _targetWin.focus();
        }
        catch (e) { }
    }
}
async function renderGuideBookmarklets() {
    const box = $('guideBm');
    box.innerHTML = '';
    if (!_calibOp)
        return;
    const res = await jget('/agent/operators');
    const o = (res.operators || []).find(function (x) { return x.op_id === _calibOp; });
    if (!o)
        return;
    [['🕷 Arachne 수집', o.bookmarklet], ['🕷 CSP 우회형', o.bookmarklet_inline]].forEach(function (pair) {
        if (!pair[1])
            return;
        const a = document.createElement('a');
        a.className = 'bm';
        a.textContent = pair[0];
        a.setAttribute('href', pair[1]);
        a.onclick = function (e) { e.preventDefault(); showToast('여기서 누르는 게 아니라 북마크바로 끌어다 놓으세요', false); };
        box.appendChild(a);
    });
}
async function stopPick() { if (_pickActive) {
    await togglePick();
} }
async function togglePick() {
    if (!_calibOp)
        return;
    _pickActive = !_pickActive;
    await jpost('/agent/pick?op=' + encodeURIComponent(_calibOp), { on: _pickActive });
    if (!_pickActive && _pickTargetBtn) {
        _pickTargetBtn.classList.remove('on');
        _pickTargetBtn = null;
        _pickTargetWrap = null;
        _pickTargetInput = null;
    }
}
async function saveRecipe() {
    if (!_calibOp) {
        return;
    }
    const name = $('recName').value.trim();
    const host = $('recHost').value.trim();
    if (!name) {
        $('recMsg').innerHTML = '<span class="warn">이름 필요</span>';
        return;
    }
    if (!host) {
        $('recMsg').innerHTML = '<span class="warn">적용 대상 호스트 필요</span>';
        return;
    }
    const extract = _steps.filter(s => ACTION_SCHEMA[s.action] && ACTION_SCHEMA[s.action].category === 'extract').pop() || null;
    const steps = _steps.filter(s => !(ACTION_SCHEMA[s.action] && ACTION_SCHEMA[s.action].category === 'extract'));
    const body = { name, host, steps, extract };
    if (_editRecipeId)
        body.recipe_id = _editRecipeId; // 불러온 레시피면 갱신
    const r = await jpost('/agent/recipes?op=' + encodeURIComponent(_calibOp), body);
    _editRecipeId = r.recipe_id || _editRecipeId;
    $('recMsg').innerHTML = '<span class="ok">저장됨: ' + esc(r.name || name) + ' → 적용 대상 ' + esc(host) + '</span>';
    loadRecipes();
}
async function loadRecipes() {
    const res = await jget('/agent/recipes'); // 전체 레시피 목록
    let h = '<tr><th>이름</th><th>적용 대상(호스트)</th><th>구성</th><th>갱신</th><th>동작</th></tr>';
    for (const r of (res.recipes || [])) {
        const where = r.host
            ? '<b title="내부 site_id: ' + esc(r.site_id || '-') + '">' + esc(r.host) + '</b>'
            : '<span class="warn">호스트 미지정</span>';
        h += '<tr><td>' + esc(r.name) + '</td><td>' + where + '</td>'
            + '<td>' + ((r.steps || []).length) + '단계' + (r.extract ? ' + 추출' : ' (추출 없음)') + '</td>'
            + '<td class="mut">' + esc((r.updated_at || '').slice(0, 19)) + '</td>'
            + '<td><button class="sec" onclick="loadRecipeToTimeline(' + jsq(r.recipe_id) + ')">불러오기</button> '
            + '<button class="danger" onclick="delRecipe(' + jsq(r.recipe_id) + ')">삭제</button></td></tr>';
    }
    $('recipeList').innerHTML = (res.recipes && res.recipes.length) ? h : '<tr><td class="mut">레시피 없음</td></tr>';
}
async function loadRecipeToTimeline(rid) {
    const r = await jget('/agent/recipes/' + encodeURIComponent(rid));
    _steps = (r.steps || []).slice();
    if (r.extract)
        _steps.push(r.extract);
    _editRecipeId = r.recipe_id;
    _editIdx = -1;
    $('recName').value = r.name || '';
    $('recHost').value = r.host || '';
    renderSteps();
    $('recMsg').innerHTML = '<span class="ok">불러옴: ' + esc(r.name) + ' — 수정 후 저장하면 같은 레시피 갱신</span>';
}
async function delRecipe(rid) {
    await jdel('/agent/recipes/' + encodeURIComponent(rid));
    if (_editRecipeId === rid) {
        _editRecipeId = '';
    }
    loadRecipes();
}
showTab('home');
