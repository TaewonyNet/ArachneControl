"use strict";
/// <reference path="./actions.gen.d.ts" />
/**
 * 교정 타임라인의 액션 입력 칸 정의(ACTION_SCHEMA)와 순수 함수 — 관리 UI(src/arachne/ui) 스크립트 모드.
 *
 * 정의의 단일 출처는 서버 Pydantic 모델(domain/actions.py)이다. 여기 칸 정의는 화면 전용(라벨·위젯·모드)이고,
 * toPayload 가 만드는 값은 생성된 타입(actions.gen.d.ts)으로 묶여 있어 서버와 어긋나면 tsc 가 실패한다.
 * 키도 UI 액션 전부를 요구한다 — 서버에 액션이 생기거나 빠지면 여기서 컴파일 오류.
 */
const ACTION_SCHEMA = {
    extract: { label: '📋 목록 가져오기 (추출)', category: 'extract',
        fields: [
            { key: 'selector', type: 'selector', label: '가져올 목록 셀렉터', placeholder: 'li a[href*="/view/"]', required: true },
            { key: 'fields', type: 'tags', label: '필드', placeholder: 'text, href … Enter로 추가', default: ['text', 'href'] },
        ],
        toPayload: function (v) { return { action: 'extract', selector: v.selector || '', fields: (v.fields && v.fields.length) ? v.fields : ['text', 'href'] }; },
        fromPayload: function (s) { return { selector: s.selector || '', fields: s.fields || ['text', 'href'] }; },
        summary: function (s) { return (s.fields || []).join(', '); },
    },
    read_clipboard: { label: '📎 클립보드 읽기 (실험적)', category: 'extract',
        fields: [],
        toPayload: function () { return { action: 'read_clipboard' }; },
        fromPayload: function () { return {}; },
        summary: function () { return 'clipboard-read 권한·탭 포커스 필요'; },
    },
    fetch_image: { label: '🖼 바이너리 업로드 (img src 경유, 실험적)', category: 'extract',
        fields: [
            { key: 'selector', type: 'selector', label: 'img 요소 셀렉터(src만 있으면 이미지가 아니어도 됨)', placeholder: 'img.result', required: true },
        ],
        toPayload: function (v) { return { action: 'fetch_image', selector: v.selector || '' }; },
        fromPayload: function (s) { return { selector: s.selector || '' }; },
        summary: function () { return '세션 쿠키 포함 fetch → 서버 업로드(이미지 한정 아님)'; },
    },
    frame_extract: { label: '🪟 iframe 추출 (같은 출처 상세)', category: 'extract',
        fields: [
            { key: 'url', type: 'text', label: '대상 상세 URL(같은 출처)', placeholder: 'https://site/detail/1', required: true },
            { key: 'selector', type: 'selector', label: '셀렉터', placeholder: '.headline', required: true },
            { key: 'fields', type: 'tags', label: '필드', default: ['text'] },
            { key: 'wait_ms', type: 'number', label: '로드 대기(ms)', default: 6000 },
        ],
        toPayload: function (v) {
            return { action: 'frame_extract', url: v.url || '', selector: v.selector || '',
                fields: (v.fields && v.fields.length) ? v.fields : ['text'], wait_ms: v.wait_ms ? parseInt(v.wait_ms, 10) : 6000 };
        },
        fromPayload: function (s) {
            return { url: s.url || '', selector: s.selector || '', fields: s.fields || ['text'],
                wait_ms: s.wait_ms != null ? s.wait_ms : 6000 };
        },
        summary: function (s) { return s.url || ''; },
    },
    frame_tour: { label: '🪟 iframe 전면 순회 (다중 상세)', category: 'extract',
        fields: [
            { key: 'urls', type: 'urllist', label: '대상 상세 URL 목록(줄마다 하나)', placeholder: 'https://site/detail/1\nhttps://site/detail/2', required: true },
            { key: 'selector', type: 'selector', label: '각 상세의 셀렉터', placeholder: '.headline', required: true },
            { key: 'fields', type: 'tags', label: '필드', default: ['text'] },
            { key: 'dwell_ms', type: 'number', label: '페이지당 체류(ms)', default: 1500 },
            { key: 'wait_ms', type: 'number', label: '로드 대기(ms)', default: 6000 },
        ],
        toPayload: function (v) {
            return { action: 'frame_tour', urls: v.urls || [], selector: v.selector || '',
                fields: (v.fields && v.fields.length) ? v.fields : ['text'],
                dwell_ms: v.dwell_ms ? parseInt(v.dwell_ms, 10) : 1500, wait_ms: v.wait_ms ? parseInt(v.wait_ms, 10) : 6000 };
        },
        fromPayload: function (s) {
            return { urls: s.urls || [], selector: s.selector || '', fields: s.fields || ['text'],
                dwell_ms: s.dwell_ms != null ? s.dwell_ms : 1500, wait_ms: s.wait_ms != null ? s.wait_ms : 6000 };
        },
        summary: function (s) { return (s.urls || []).length + '개 URL'; },
    },
    click: { label: '👆 클릭 (변형)', category: 'transform',
        fields: [{ key: 'selector', type: 'selector', label: '대상 셀렉터', placeholder: '.more · #btn', required: true }],
        toPayload: function (v) { return { action: 'click', selector: v.selector || '' }; },
        fromPayload: function (s) { return { selector: s.selector || '' }; },
        summary: function () { return ''; },
    },
    hover: { label: '🖱 호버 (변형)', category: 'transform',
        fields: [{ key: 'selector', type: 'selector', label: '대상 셀렉터', placeholder: '.more · #btn', required: true }],
        toPayload: function (v) { return { action: 'hover', selector: v.selector || '' }; },
        fromPayload: function (s) { return { selector: s.selector || '' }; },
        summary: function () { return ''; },
    },
    scroll: { label: '↕ 스크롤 (변형)', category: 'transform',
        fields: [
            { key: 'mode', type: 'enum', label: '어디까지 스크롤?', default: 'bottom',
                options: [{ v: 'bottom', l: '끝까지' }, { v: 'selector', l: '셀렉터' }, { v: 'px', l: '픽셀' }] },
            { key: 'value', type: 'dynamic', dependsOn: 'mode', variants: {
                    bottom: null,
                    selector: { type: 'selector', label: '대상 셀렉터', placeholder: '#more' },
                    px: { type: 'number', label: '픽셀(px)', placeholder: '800', default: 800 },
                } },
        ],
        toPayload: function (v) {
            if (v.mode === 'px') {
                return { action: 'scroll', by: v.value ? parseInt(v.value, 10) : 800 };
            }
            return { action: 'scroll', to: v.mode === 'bottom' ? 'bottom' : (v.value || '') };
        },
        fromPayload: function (s) {
            if (s.by != null) {
                return { mode: 'px', value: String(s.by) };
            }
            if (s.to === 'bottom' || !s.to) {
                return { mode: 'bottom', value: '' };
            }
            return { mode: 'selector', value: s.to };
        },
        summary: function (s) { return s.by != null ? ('by ' + s.by + 'px') : ('→ ' + (s.to || 'bottom')); },
    },
    swipe: { label: '↔ 밀기/슬라이드 (변형)', category: 'transform',
        fields: [
            { key: 'selector', type: 'selector', label: '슬라이드 컨테이너 셀렉터', placeholder: '#rail', required: true },
            { key: 'times', type: 'number', label: '횟수', default: 3 },
        ],
        toPayload: function (v) { return { action: 'swipe', selector: v.selector || '', direction: 'left', times: v.times ? parseInt(v.times, 10) : 3 }; },
        fromPayload: function (s) { return { selector: s.selector || '', times: s.times != null ? s.times : 3 }; },
        summary: function (s) { return (s.times != null ? s.times : 1) + '회'; },
    },
    wait: { label: '⏳ 기다리기 (변형)', category: 'transform',
        fields: [
            { key: 'mode', type: 'enum', label: '무엇을 기다릴까?', default: 'selector',
                options: [{ v: 'selector', l: '요소' }, { v: 'ms', l: '시간(ms)' }] },
            { key: 'value', type: 'dynamic', dependsOn: 'mode', variants: {
                    selector: { type: 'selector', label: '대기할 요소', placeholder: '#loaded' },
                    ms: { type: 'number', label: '밀리초', placeholder: '500', default: 500 },
                } },
        ],
        toPayload: function (v) {
            if (v.mode === 'ms') {
                return { action: 'wait', ms: v.value ? parseInt(v.value, 10) : 500 };
            }
            return { action: 'wait', until: v.value || '' };
        },
        fromPayload: function (s) {
            if (s.ms != null) {
                return { mode: 'ms', value: String(s.ms) };
            }
            return { mode: 'selector', value: s.until || '' };
        },
        summary: function (s) { return s.ms != null ? (s.ms + 'ms') : ('until ' + (s.until || '')); },
    },
    drag: { label: '✋ 드래그 (변형)', category: 'transform',
        fields: [
            { key: 'from_sel', type: 'selector', label: '시작 셀렉터', placeholder: '.from', required: true },
            { key: 'to_sel', type: 'selector', label: '끝 셀렉터', placeholder: '.to', required: true },
        ],
        toPayload: function (v) { return { action: 'drag', from_sel: v.from_sel || '', to_sel: v.to_sel || '' }; },
        fromPayload: function (s) { return { from_sel: s.from_sel || '', to_sel: s.to_sel || '' }; },
        summary: function (s) { return '→ ' + (s.to_sel || ''); },
    },
    type: { label: '✍ 텍스트 입력 (변형)', category: 'transform',
        fields: [
            { key: 'selector', type: 'selector', label: '입력 대상 셀렉터', placeholder: 'textarea, [contenteditable]', required: true },
            { key: 'text', type: 'textarea', label: '입력할 텍스트', placeholder: '여기에 채울 텍스트…' },
            { key: 'submit', type: 'checkbox', label: '전송', hint: '입력 후 Enter 전송', default: false },
        ],
        toPayload: function (v) { return { action: 'type', selector: v.selector || '', text: v.text || '', submit: !!v.submit }; },
        fromPayload: function (s) { return { selector: s.selector || '', text: s.text || '', submit: !!s.submit }; },
        summary: function (s) { const t = (s.text || '').slice(0, 24); return t + (s.text && s.text.length > 24 ? '…' : '') + (s.submit ? ' ⏎' : ''); },
    },
};
// 스키마의 default 값들을 모아 액션별 초기 폼 값을 만든다.
function defaultValuesFor(action) {
    const schema = ACTION_SCHEMA[action];
    const v = {};
    schema.fields.forEach(function (f) {
        if (f.type === 'dynamic') {
            const mode = f.dependsOn || '';
            const modeField = schema.fields.find(function (x) { return x.key === mode; });
            v[mode] = v[mode] || (modeField && modeField.default) || '';
            const variant = f.variants ? f.variants[v[mode]] : null;
            v[f.key] = variant && variant.default != null ? String(variant.default) : '';
        }
        else if (f.default != null) {
            v[f.key] = Array.isArray(f.default) ? f.default.slice() : f.default;
        }
        else {
            v[f.key] = f.type === 'tags' || f.type === 'urllist' ? [] : '';
        }
    });
    return v;
}
// 행 첫 칸(인자) 표시값 + "필수인데 비어있음" 경고 여부.
// scroll/wait처럼 모드에 따라 셀렉터 없이도(픽셀·ms) 완결되는 액션은 경고 대상이 아니다 —
// 정적(고정) required 필드만 검사한다(동적 필드는 렌더링 시 항상 기본값이 채워지므로 제외).
function stepArgSummary(s) {
    // 액션 종류별 엔트리를 하나의 형태로 다룬다(s.action 으로 고른 엔트리라 s 와 짝이 맞는다).
    const schema = ACTION_SCHEMA[s.action];
    if (!schema)
        return { text: '', warn: false };
    const values = schema.fromPayload(s);
    // 'value'(scroll/wait 동적 필드)는 제외 — schema.summary()가 이미 그 값을 포함해 표현하므로
    // (예: "by 800px") 여기서 또 넣으면 같은 정보가 두 번 표시된다.
    const primary = values.selector || values.url || values.from_sel
        || (values.urls && values.urls.length && values.urls[0]) || '';
    const missingStatic = schema.fields.some(function (f) {
        return f.type !== 'dynamic' && f.required && !(values[f.key] && (!Array.isArray(values[f.key]) || values[f.key].length));
    });
    return { text: primary || schema.summary(s) || '(값 없음)', warn: missingStatic && !primary };
}
