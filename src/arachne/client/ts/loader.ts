/**
 * Arachne Loader v2 — 커맨드 인터프리터 (ES2017 타깃)
 *
 * 북마크릿 = 순수 로더(불변). 이 파일이 서버 제공 인터프리터.
 * 커맨드는 window._aaq.push(command) 로 삽입. 이 파일이 로드되면
 * 큐를 드레인하고 이후 push를 즉시 dispatch한다.
 *
 * ES2017 안전 문법: async/await, 화살표, 템플릿, Object.entries OK.
 * 금지: 객체스프레드, ?., ??, top-level await.
 */

import type { Command } from "./commands";
import { genSelector, extractItems, parseScriptSrc, swipeVector } from "./dom_utils";
import { browserEnv, createActionRunner } from "./actions";
import type { ActionSpec } from "./actions";
import type { Item } from "./dom_utils";

// ---------------------------------------------------------------------------
// op / 서버오리진 — 자기 <script src>에서 파싱 (서버 템플릿 주입 안 함)
// ---------------------------------------------------------------------------

interface InlineMeta {
    origin: string;
    op: string;
    allowScript?: boolean;
    requestClipboard?: boolean;
}

function resolveScriptMeta(): {
    origin: string; op: string; allowScript: boolean; requestClipboard: boolean; inline: boolean; handoff: boolean;
} {
    // 인라인 북마크릿 경로(D-csp-script-src 대응): <script src> 없이 로더 전체를
    // 북마크릿 본문에 직접 실행하는 경우(대상 사이트 script-src가 외부 스크립트 태그를
    // 막을 때), document.currentScript가 없다 — 북마크릿이 실행 직전에 심어둔
    // window.__ARACHNE_INLINE__ 을 최우선으로 쓴다(있으면 src 파싱 자체를 건너뜀).
    var inline = (window as unknown as { __ARACHNE_INLINE__?: InlineMeta }).__ARACHNE_INLINE__;
    if (inline && inline.origin && inline.op) {
        return {
            origin: inline.origin, op: inline.op,
            allowScript: inline.allowScript === true, requestClipboard: inline.requestClipboard === true,
            inline: true, handoff: false,
        };
    }

    var src = "";
    // document.currentScript 우선 (모던 브라우저)
    var cs = document.currentScript as HTMLScriptElement | null;
    if (cs && cs.src) {
        src = cs.src;
    } else {
        // 폴백: 마지막 <script> 태그
        var scripts = document.getElementsByTagName("script");
        if (scripts.length > 0) {
            src = scripts[scripts.length - 1].src || "";
        }
    }

    var meta = parseScriptSrc(src, window.location.origin);
    // 보안 opt-in: script 커맨드(임의 JS 실행)는 로더 src에 ?allowScript=1 이
    // 명시된 경우(운영자가 북마크릿에 직접 박은 경우)에만 활성. 기본 비활성.
    var allow = false;
    // opt-in: read_clipboard 액션(실험적)을 쓰려면 clipboard-read 권한이 그 origin에
    // 사전 승인돼 있어야 한다. 로더 src에 ?requestClipboard=1 이 명시된 경우에만, 시작
    // 시점(북마크릿 클릭의 user-activation 윈도 안)에 1회 읽기를 시도해 브라우저 네이티브
    // 권한 프롬프트를 띄운다 — 결과는 버리고 오직 프롬프트 노출용. 기본 비활성(불필요한
    // 사이트에서 뜬금없이 권한 팝업이 뜨지 않도록).
    var reqClip = false;
    // handoff=1: 연결된 탭이 연 모바일 크기 창에 넘겨받은 로더(아래 openMobileWindow) —
    // 사이트 자동 수집(commands.js)을 다시 돌리지 않는다(같은 페이지 중복 수집 방지).
    var handoff = false;
    try {
        if (src) {
            var u = new URL(src);
            allow = u.searchParams.get("allowScript") === "1";
            reqClip = u.searchParams.get("requestClipboard") === "1";
            handoff = u.searchParams.get("handoff") === "1";
        }
    } catch (e) { /* 파싱 실패 = 전부 비활성 유지 */ }
    return {
        origin: meta.origin, op: meta.op, allowScript: allow, requestClipboard: reqClip,
        inline: false, handoff: handoff,
    };
}

var _meta = resolveScriptMeta();
var SERVER_ORIGIN: string = _meta.origin;
var SCRIPT_OP: string = _meta.op;
var ALLOW_SCRIPT: boolean = _meta.allowScript;

if (_meta.requestClipboard && navigator.clipboard && navigator.clipboard.readText) {
    // 결과는 버림 — 오직 권한 프롬프트를 사용자 앞에 띄우기 위한 1회성 호출.
    navigator.clipboard.readText().catch(function() { /* 거부/미허용 — 조용히 무시 */ });
}

// ---------------------------------------------------------------------------
// 식별 헬퍼 — client_id(도메인별 익명 세션) · task_id(수집 단위)
// ---------------------------------------------------------------------------

function randHex(n: number): string {
    var out = "";
    // 암호학적 난수 우선(client_id·task_id·JSONP 콜백명 예측 차단). 미지원 시 폴백.
    try {
        var c = (window.crypto || (window as unknown as { msCrypto?: Crypto }).msCrypto);
        if (c && c.getRandomValues) {
            var buf = new Uint8Array(n);
            c.getRandomValues(buf);
            for (var i = 0; i < n; i++) { out += (buf[i] & 0xf).toString(16); }
            return out;
        }
    } catch (e) { /* 폴백 */ }
    for (var j = 0; j < n; j++) {
        out += Math.floor(Math.random() * 16).toString(16);
    }
    return out;
}

function getClientId(): string {
    var cid = localStorage.getItem("arachne_cid");
    if (!cid) {
        cid = "c_" + randHex(16) + "." + Date.now();
        localStorage.setItem("arachne_cid", cid);
    }
    return cid;
}

function newTaskId(): string {
    // 서버는 task_id로 str을 허용(UUID|str). 클라가 수집 단위로 발급.
    return "t_" + Date.now() + "_" + randHex(8);
}

// ---------------------------------------------------------------------------
// 핸들러 구현 (각 1함수)
// ---------------------------------------------------------------------------

function handleCollect(c: Extract<Command, { cmd: "collect" }>): void {
    // 추출 결과를 CORS-free 비콘으로 서버에 적재(collect = 추출→전송, op 귀속).
    sendCollection(c.selector, extractItems(c.selector, c.fields));
}

function sendCollection(
    selector: string,
    items: Array<{ field: string; value: string | null }>,
): void {
    // CollectionEnvelope 형태(서버 GET 비콘 /api/v1/collect.json?envelope=).
    var env = {
        task_id: newTaskId(),
        stage: "script",
        target: window.location.hostname,
        collected_at: new Date().toISOString(),
        payload: { selector: selector, items: items },
        client_meta: { url: window.location.href, ua: navigator.userAgent },
        op_id: SCRIPT_OP,
        client_id: getClientId(),
        sig: null,
    };
    var img = new Image();
    img.src = SERVER_ORIGIN + "/api/v1/collect.json?envelope="
        + encodeURIComponent(JSON.stringify(env));
}

function handleBeacon(c: Extract<Command, { cmd: "beacon" }>): void {
    // 보안: 송출 대상(c.to)을 서버 오리진으로 제한 — 임의 외부 도메인 exfil 채널 차단.
    var to = String(c.to || "");
    if (to.indexOf(SERVER_ORIGIN + "/") !== 0 && to !== SERVER_ORIGIN) {
        console.warn("[Arachne] beacon 차단(서버 오리진 외 대상):", to);
        return;
    }
    // CORS-free 이미지 비콘 전송
    var img = new Image();
    img.src = to + "?d=" + encodeURIComponent(JSON.stringify(c.data));
}

function handleSet(c: Extract<Command, { cmd: "set" }>): void {
    var raw = localStorage.getItem(c.key);
    var arr: unknown[] = [];
    if (raw) {
        try {
            var parsed = JSON.parse(raw);
            if (Array.isArray(parsed)) {
                arr = parsed;
            }
        } catch (e) {
            arr = [];
        }
    }
    arr.push(c.value);
    localStorage.setItem(c.key, JSON.stringify(arr));
}

function handleOnClick(c: Extract<Command, { cmd: "on-click" }>): void {
    var elements = document.querySelectorAll(c.selector);
    elements.forEach(function(el) {
        el.addEventListener("click", function() {
            c.then.forEach(function(subCmd) {
                dispatchCommand(subCmd);
            });
        });
    });
}

function handleDefineButton(c: Extract<Command, { cmd: "define-button" }>): void {
    var btn = document.createElement("button");
    btn.textContent = c.label;
    btn.style.cssText = "position:fixed;bottom:16px;right:16px;z-index:99999;padding:8px 16px;background:#1a73e8;color:#fff;border:none;border-radius:4px;cursor:pointer;font-size:14px;";
    btn.addEventListener("click", function() {
        c.on.forEach(function(subCmd) {
            dispatchCommand(subCmd);
        });
    });
    document.body.appendChild(btn);
}

interface SyncItem {
    site_id: string | null;
    received_at: string;
}
interface SyncResponse {
    delta: SyncItem[];
}

function handleSync(c: Extract<Command, { cmd: "sync" }>): void {
    // specs/16 §7: CORS-free JSONP date-delta pull → site_id별 localStorage 누적.
    // 서버=정본. cursor 이후 델타만 받아 캐시 누적 + cursor 갱신.
    var cbName = "__arachneSync_" + randHex(8);
    var win = window as unknown as Record<string, unknown>;
    win[cbName] = function(resp: SyncResponse): void {
        var delta = (resp && resp.delta) ? resp.delta : [];
        delta.forEach(function(item) {
            var key = "arachne_site_" + (item.site_id || "unknown");
            var raw = localStorage.getItem(key);
            var arr: unknown[] = [];
            if (raw) {
                try {
                    var p = JSON.parse(raw);
                    if (Array.isArray(p)) { arr = p; }
                } catch (e) { arr = []; }
            }
            arr.push(item);
            localStorage.setItem(key, JSON.stringify(arr));
        });
        if (delta.length > 0) {
            // cursor = 마지막 델타 시각(다음 동기화 시작점)
            localStorage.setItem("arachne_cursor", delta[delta.length - 1].received_at);
        }
        try { delete win[cbName]; } catch (e) { win[cbName] = undefined; }
    };
    var s = document.createElement("script");
    // target: 이 페이지의 호스트 — 서버는 이 사이트 데이터만 준다(다른 사이트 수집분이 이 저장소로 안 넘어옴).
    s.src = SERVER_ORIGIN + "/api/v1/sync.js?op=" + encodeURIComponent(SCRIPT_OP)
        + "&target=" + encodeURIComponent(location.hostname)
        + "&since=" + encodeURIComponent(c.cursor || "")
        + "&cb=" + cbName;
    s.async = true;
    var host = document.body || document.head || document.documentElement;
    host.appendChild(s);
}

function handleScript(c: Extract<Command, { cmd: "script" }>): void {
    // 보안: 임의 JS 실행(RCE 표면). 기본 비활성 — 컨트롤 서버 응답이 신뢰 경계
    // 전체를 끌어올리므로, 운영자가 로더 src에 ?allowScript=1 을 명시한 경우에만 실행.
    if (!ALLOW_SCRIPT) {
        console.warn("[Arachne] script 커맨드 차단 — opt-in 필요(loader src ?allowScript=1)");
        return;
    }
    // escape-hatch: eval (opt-in 시에만 도달)
    try {
        new Function(c.code)();
    } catch (e) {
        console.error("[Arachne] script 핸들러 오류", e);
    }
}

// ---------------------------------------------------------------------------
// 핸들러 레지스트리 + dispatch
// ---------------------------------------------------------------------------

type HandlerMap = {
    [K in Command["cmd"]]: (c: Extract<Command, { cmd: K }>) => void;
};

var handlers: HandlerMap = {
    "collect": handleCollect,
    "beacon": handleBeacon,
    "set": handleSet,
    "on-click": handleOnClick,
    "define-button": handleDefineButton,
    "sync": handleSync,
    "script": handleScript,
};

function dispatchCommand(c: Command): void {
    var handler = (handlers as Record<string, (c: Command) => void>)[c.cmd];
    if (handler) {
        handler(c);
    } else {
        console.warn("[Arachne] 알 수 없는 cmd:", c.cmd);
    }
}

// ---------------------------------------------------------------------------
// 큐 초기화 + push 오버라이드
// ---------------------------------------------------------------------------

declare global {
    interface Window {
        _aaq: Command[];
    }
}

window._aaq = window._aaq || [];

// 기존 버퍼 드레인 (로드 전 push된 커맨드)
var _buffered = window._aaq.slice();

// push를 즉시 dispatch 하는 오버라이드
(window._aaq as unknown as { push: (c: Command) => void }).push = function(c: Command): void {
    dispatchCommand(c);
};

// 버퍼 드레인
_buffered.forEach(function(c) {
    dispatchCommand(c);
});

// ---------------------------------------------------------------------------
// 서버 제어 커맨드 프로그램 자가 로드 (북마크릿 불변 — 서버만 바꾸면 전체 갱신)
// CORS-free: <script src=서버/agent/commands.js> 로 커맨드 시퀀스를 _aaq에 push.
// ---------------------------------------------------------------------------

function loadCommandProgram(): void {
    if (!SCRIPT_OP) {
        // op 없으면 자가 구동 생략(테스트/직접 push 경로는 그대로 동작).
        return;
    }
    var s = document.createElement("script");
    s.src = SERVER_ORIGIN + "/agent/commands.js?op=" + encodeURIComponent(SCRIPT_OP)
        + "&target=" + encodeURIComponent(window.location.hostname);
    s.async = true;
    var host = document.body || document.head || document.documentElement;
    host.appendChild(s);
}

// 중복 주입 가드: 같은 페이지에 v2 로더가 두 번 들어와도 네트워크 부작용
// (commands.js 자가로드 · 폴링)을 한 번만 — 이중 폴링/중복 명령 실행 방지.
var _gw = window as unknown as Record<string, unknown>;
var _alreadyLoaded = _gw["__arachneV2Loaded"] === true;
_gw["__arachneV2Loaded"] = true;

if (!_alreadyLoaded && !_meta.handoff) {
    loadCommandProgram();
}

// ---------------------------------------------------------------------------
// 라이브 교정 제어 (specs/17): 2초 폴링 + trial 실행 + 클릭-픽
// ---------------------------------------------------------------------------

interface ControlCmd {
    cmd: string;
    selector?: string;
    fields?: string[];
    on?: boolean;
    spec?: ActionSpec;
    width?: number;
    height?: number;
}

function uiHost(): HTMLElement {
    return document.body || document.head || document.documentElement;
}

// 교정/클릭-픽 결과 회신(서버 trials 히스토리 + 라이브 세션).
function sendTrial(selector: string, items: Item[]): void {
    var env = {
        op: SCRIPT_OP,
        host: window.location.hostname,
        selector: selector,
        payload: { items: items, count: items.length },
    };
    var img = new Image();
    img.src = SERVER_ORIGIN + "/api/v1/trial.json?envelope="
        + encodeURIComponent(JSON.stringify(env));
}

// ArrayBuffer → base64. String.fromCharCode.apply(null, hugeArray)는 큰 배열에서
// 콜스택을 넘길 수 있어 8192바이트씩 나눠 처리한다.
function arrayBufferToBase64(buf: ArrayBuffer): string {
    var bytes = new Uint8Array(buf);
    var binary = "";
    var step = 8192;
    for (var i = 0; i < bytes.length; i += step) {
        var sub = bytes.subarray(i, i + step);
        binary += String.fromCharCode.apply(null, Array.prototype.slice.call(sub));
    }
    return btoa(binary);
}

// fetch_image 실험적 액션의 업로드 경로 — <img> GET 비콘을 여러 조각으로 나눠 순차
// 전송(HTTP/2 헤더 크기 실측 상한 ~65KB 대비 여유 있게 CHUNK_B64_CHARS로 자른다).
// 서버(/api/v1/blob-chunk.json)가 idx/total로 재조립한다.
function uploadImageChunked(buf: ArrayBuffer, contentType: string): void {
    var CHUNK_B64_CHARS = 30000;
    var b64 = arrayBufferToBase64(buf);
    var total = Math.max(1, Math.ceil(b64.length / CHUNK_B64_CHARS));
    var uploadId = randHex(8);
    function sendChunk(i: number): void {
        if (i >= total) { return; }
        var chunk = b64.slice(i * CHUNK_B64_CHARS, (i + 1) * CHUNK_B64_CHARS);
        var img = new Image();
        img.src = SERVER_ORIGIN + "/api/v1/blob-chunk.json?op=" + encodeURIComponent(SCRIPT_OP)
            + "&upload_id=" + uploadId + "&idx=" + i + "&total=" + total
            + "&content_type=" + encodeURIComponent(contentType)
            + "&data=" + encodeURIComponent(chunk);
        setTimeout(function() { sendChunk(i + 1); }, 20);
    }
    sendChunk(0);
}

function handleControl(cmds: ControlCmd[]): void {
    cmds.forEach(function(c) {
        if (c.cmd === "idle") {
            // 어드민 이탈 — 느린 하트비트로만 전환(폴 콜백에서 처리). 여기선 무시.
            return;
        } else if (c.cmd === "action" && c.spec) {
            executeAction(c.spec);
        } else if (c.cmd === "trial-collect" && c.selector) {
            var n = markMatches(c.selector);
            updateBanner(c.selector, n);
            sendTrial(c.selector, extractItems(c.selector, c.fields || ["text", "href"]));
        } else if (c.cmd === "pick") {
            setPickMode(c.on === true);
        } else if (c.cmd === "mobile") {
            offerMobileWindow(c.width || 390, c.height || 844);
        }
    });
}

// DOM 액션은 actions.ts(단위 테스트됨)가 받은 순서대로 하나씩 실행하고, 여기는 결과 전송·하이라이트와
// 브라우저 전용 액션(executeOtherAction)만 맡는다(specs/17 §2~3).
var runAction = createActionRunner(browserEnv(), function(spec, verify) {
    if (spec.action === "extract" && spec.selector) { markMatches(spec.selector); }
    return sendActionResult(spec.action, verify);
}, executeOtherAction);

function executeAction(spec: ActionSpec): void {
    runAction(spec);
}

function executeOtherAction(spec: ActionSpec): void {
    var a = spec.action;
    if (a === "drag") {
        executeDrag(spec);
    } else if (a === "swipe" && spec.selector) {
        executeSwipe(spec);
    } else if (a === "read_clipboard") {
        // 실험적: clipboard-read 권한 사전 승인 + 탭 포커스 필요(둘 다 아니면 실패 회신).
        var nav = navigator as Navigator & { clipboard?: { readText?: () => Promise<string> } };
        if (nav.clipboard && nav.clipboard.readText) {
            nav.clipboard.readText().then(function(text) {
                sendActionResult("read_clipboard", { ok: true, text: text, focused: document.hasFocus() });
            }).catch(function(e) {
                sendActionResult("read_clipboard", {
                    ok: false, error: String((e && e.message) || e), focused: document.hasFocus(),
                });
            });
        } else {
            sendActionResult("read_clipboard", { ok: false, error: "clipboard API 미지원", focused: document.hasFocus() });
        }
    } else if (a === "fetch_image" && spec.selector) {
        // 실험적: <img>의 절대 src를 세션 쿠키 포함(same-origin/CORS-credentialed)해서
        // fetch — 대상 사이트 자기 도메인(assets.grok.com 등)이라 보통 connect-src에
        // 포함돼 허용된다. 받은 바이트는 fetch() POST가 아니라 <img> GET 비콘(청크 분할)
        // 으로 서버에 올린다 — 실측(grok.com): connect-src는 외부 도메인 fetch를
        // 차단하지만 img-src는 https: 와일드카드라 GET 비콘은 통과한다.
        // last=true면 매칭 요소 중 마지막(문서 순서) 것을 대상으로 — 대화형 UI에서 최신
        // 메시지의 이미지를 집어야 할 때, querySelector 기본(첫 매칭)은 옛 메시지를 잡는다.
        var imatches = document.querySelectorAll(spec.selector);
        var iel = (spec.last ? imatches[imatches.length - 1] : imatches[0]) as HTMLImageElement | undefined;
        if (!iel || !iel.src) {
            sendActionResult("fetch_image", { ok: false, error: "이미지 요소를 찾지 못함", stage: "select" });
        } else {
            var imgUrl = iel.src;
            fetch(imgUrl, { credentials: "include" }).then(function(resp) {
                if (!resp.ok) { throw new Error("HTTP " + resp.status); }
                var ct = resp.headers.get("content-type") || "application/octet-stream";
                return resp.arrayBuffer().then(function(buf) {
                    uploadImageChunked(buf, ct);
                });
            }).catch(function(e) {
                sendActionResult("fetch_image", {
                    ok: false, stage: "download",
                    error: String((e && e.name) || "") + ": " + String((e && e.message) || e),
                });
            });
        }
    } else if (a === "frame_extract" && spec.selector && spec.url) {
        executeFrameExtract(spec);
    } else if (a === "frame_tour" && spec.selector && spec.urls && spec.urls.length) {
        executeFrameTour(spec);
    }
}

// iframe 에 실린 문서의 HTTP 상태가 4xx/5xx 면 "http_<코드>" (없는 상세 페이지를 성공 0건으로 알리지 않도록).
// Navigation Timing 의 responseStatus 를 쓴다 — 지원 안 하는 브라우저는 null(판정 생략).
function frameHttpError(win: Window | null): string | null {
    try {
        var perf = win ? win.performance : null;
        var nav = perf && perf.getEntriesByType ? perf.getEntriesByType("navigation")[0] as unknown as { responseStatus?: number } : null;
        var st = nav && typeof nav.responseStatus === "number" ? nav.responseStatus : 0;
        return st >= 400 ? "http_" + st : null;
    } catch (e) {
        return null;
    }
}

// 같은 출처 상세 URL들을 전면(전체화면) iframe 하나로 차례로 이동하며 각각 추출(specs/22 §5).
// frame_extract의 가시적 다중페이지 순회판. 최상위 문서 미이동 → 로더/세션 비단절.
// 사용자는 iframe이 화면 전체를 덮은 채 각 상세가 넘어가는 것을 본다.
function executeFrameTour(spec: ActionSpec): void {
    var urls = spec.urls || [];
    var ifr = document.createElement("iframe");
    // 전면 오버레이: 뷰포트 전체를 덮어 사용자가 iframe을 전체 페이지처럼 본다.
    ifr.style.cssText = "position:fixed;top:0;left:0;width:100vw;height:100vh;z-index:2147483647;border:0;margin:0;background:#fff;";
    document.body.appendChild(ifr);
    var results: Array<Record<string, unknown>> = [];
    var idx = 0;
    function cleanup(): void {
        if (ifr.parentNode) { ifr.parentNode.removeChild(ifr); }
    }
    function next(): void {
        if (idx >= urls.length) {
            cleanup();
            sendActionResult("frame_tour", {
                // 전체 ok: 한 페이지라도 추출에 성공했을 때만(전부 실패를 성공으로 알리지 않는다).
                ok: results.some(function(r) { return r.ok === true; }),
                total: urls.length, done: results.length, results: results.slice(0, 40),
            });
            return;
        }
        var raw = urls[idx];
        idx++;
        var u: URL;
        try {
            u = new URL(raw, window.location.href);
        } catch (e) {
            results.push({ url: raw, ok: false, error: "invalid_url" });
            next();
            return;
        }
        if (u.origin !== window.location.origin) {
            results.push({ url: u.href, ok: false, error: "cross_origin_blocked" });
            next();
            return;
        }
        var settled = false;
        ifr.onload = function(): void {
            if (settled) { return; }
            try {
                var doc = ifr.contentDocument;
                if (!doc || doc.location.href === "about:blank") { return; }  // 실제 src 로드 대기
                settled = true;
                var herr = frameHttpError(ifr.contentWindow);
                if (herr) {
                    results.push({ url: u.href, ok: false, error: herr });
                    setTimeout(next, 200);
                    return;
                }
                var items = extractItems(spec.selector as string, spec.fields || ["text"], doc);
                results.push({ url: u.href, ok: true, count: items.length, items: items.slice(0, 8) });
                setTimeout(next, spec.dwell_ms || 1500);   // dwell: 사용자가 이 상세를 보는 시간
            } catch (e) {
                settled = true;
                results.push({ url: u.href, ok: false, error: String(e) });
                setTimeout(next, 200);
            }
        };
        ifr.src = u.href;   // iframe 내에서만 이동(최상위 문서 불변)
        setTimeout(function(): void {
            if (!settled) {
                settled = true;
                results.push({ url: u.href, ok: false, error: "timeout" });
                next();
            }
        }, spec.wait_ms || 6000);
    }
    next();
}

// 같은 출처 상세 URL을 숨김 iframe으로 로드 → contentDocument에서 추출 → iframe 즉시 제거(specs/22).
// 최상위 문서는 이동하지 않으므로 로더/교정 세션이 끊기지 않는다. cross-origin은 즉시 거부.
function executeFrameExtract(spec: ActionSpec): void {
    var targetUrl: URL;
    try {
        targetUrl = new URL(spec.url as string, window.location.href);
    } catch (e) {
        sendActionResult("frame_extract", { ok: false, error: "invalid_url" });
        return;
    }
    if (targetUrl.origin !== window.location.origin) {
        // 클라이언트 즉시 거부(서버 왕복 없이). SOP상 contentDocument 접근도 불가.
        sendActionResult("frame_extract", { ok: false, error: "cross_origin_blocked", origin: targetUrl.origin });
        return;
    }
    var ifr = document.createElement("iframe");
    ifr.style.cssText = "position:fixed;top:-9999px;left:-9999px;width:800px;height:600px;";
    var done = false;
    function finish(result: Record<string, unknown>): void {
        if (done) { return; }
        done = true;
        if (ifr.parentNode) { ifr.parentNode.removeChild(ifr); }   // 1회성 — 즉시 제거
        sendActionResult("frame_extract", result);
    }
    ifr.onload = function(): void {
        try {
            var doc = ifr.contentDocument;
            // append 시 about:blank 초기 로드로 onload가 먼저 발화한다 —
            // 실제 src 문서가 올 때까지 무시(못 오면 timeout이 처리).
            if (!doc || doc.location.href === "about:blank") { return; }
            var herr = frameHttpError(ifr.contentWindow);
            if (herr) { finish({ ok: false, url: targetUrl.href, error: herr }); return; }
            // 기존 extractItems를 root=iframe doc으로 재사용(동일 추출 로직).
            var items = extractItems(spec.selector as string, spec.fields || ["text", "href"], doc);
            finish({ ok: true, url: targetUrl.href, count: items.length, items: items.slice(0, 40) });
        } catch (e) {
            finish({ ok: false, url: targetUrl.href, error: String(e) });
        }
    };
    document.body.appendChild(ifr);
    ifr.src = targetUrl.href;
    setTimeout(function(): void {
        finish({ ok: false, url: targetUrl.href, error: "timeout" });
    }, spec.wait_ms || 6000);
}

function executeDrag(spec: ActionSpec): void {
    var from = spec.from_sel ? document.querySelector(spec.from_sel) : null;
    var to = spec.to_sel ? document.querySelector(spec.to_sel) : null;
    var beforeRect = from ? from.getBoundingClientRect() : null;
    function fire(el: Element | null, type: string, x: number, y: number): void {
        if (!el) { return; }
        el.dispatchEvent(new MouseEvent(type, { bubbles: true, clientX: x, clientY: y }));
    }
    if (from && to) {
        var fr = from.getBoundingClientRect();
        var tr = to.getBoundingClientRect();
        fire(from, "mousedown", fr.left + 2, fr.top + 2);
        fire(from, "mousemove", tr.left + 2, tr.top + 2);
        fire(to, "mousemove", tr.left + 2, tr.top + 2);
        fire(to, "mouseup", tr.left + 2, tr.top + 2);
    }
    setTimeout(function() {
        var afterRect = from ? from.getBoundingClientRect() : null;
        var moved = (beforeRect && afterRect)
            ? Math.abs(afterRect.left - beforeRect.left) + Math.abs(afterRect.top - beforeRect.top)
            : 0;
        sendActionResult("drag", { moved: moved, dropped: !!to });
    }, 400);
}

// 슬라이딩 리스트(캐러셀) 스와이프 — 네이티브 스크롤 + 포인터/마우스 드래그 N회.
// 모든 항목이 DOM에 있으면 extract 한 번으로 충분하나, 지연로딩 캐러셀용 폴백.
function executeSwipe(spec: ActionSpec): void {
    var el = document.querySelector(spec.selector || "") as HTMLElement | null;
    if (!el) { sendActionResult("swipe", { found: 0 }); return; }
    var dir = (spec as { direction?: string }).direction || "left";
    var rect = el.getBoundingClientRect();
    var dist = ((spec as { distance?: number | null }).distance) || Math.round(rect.width * 0.8) || 300;
    var times = ((spec as { times?: number }).times) || 1;
    var vec = swipeVector(dir, dist);
    var dxScroll = vec.dx;
    var dyScroll = vec.dy;
    var beforeLeft = el.scrollLeft;

    function pointerDrag(): void {
        // 손가락 이동은 스크롤 반대방향(왼쪽 스와이프 = 오른쪽→왼쪽 드래그).
        var cx = rect.left + rect.width / 2;
        var cy = rect.top + rect.height / 2;
        var sx = cx + dxScroll / 2, sy = cy + dyScroll / 2;
        var ex = cx - dxScroll / 2, ey = cy - dyScroll / 2;
        function fire(type: string, x: number, y: number): void {
            try { el!.dispatchEvent(new PointerEvent(type, { bubbles: true, clientX: x, clientY: y, pointerId: 1 })); } catch (e) { /* noop */ }
            el!.dispatchEvent(new MouseEvent(type === "pointerdown" ? "mousedown" : type === "pointerup" ? "mouseup" : "mousemove",
                { bubbles: true, clientX: x, clientY: y }));
        }
        fire("pointerdown", sx, sy);
        fire("pointermove", (sx + ex) / 2, (sy + ey) / 2);
        fire("pointermove", ex, ey);
        fire("pointerup", ex, ey);
    }

    var i = 0;
    function stepOnce(): void {
        // 네이티브 가로/세로 스크롤(overflow 컨테이너)
        el!.scrollBy(dxScroll, dyScroll);
        pointerDrag();  // JS 캐러셀용
        i++;
        if (i < times) { setTimeout(stepOnce, 250); }
        else {
            setTimeout(function() {
                sendActionResult("swipe", {
                    found: 1, times: times,
                    scroll_delta: el!.scrollLeft - beforeLeft,
                    scroll_left: el!.scrollLeft,
                });
            }, 300);
        }
    }
    stepOnce();
}

// 결과 비콘. 서버가 응답(JSON 이라 img 는 error 로 끝남)을 주면 풀리는 Promise — 실행기가 다음 액션 전에 기다린다.
// 응답이 안 오는 경우(차단 등)를 대비해 3초 뒤엔 그냥 푼다.
function sendActionResult(action: string, verify: Record<string, unknown>): Promise<void> {
    // u·cid: extract 결과를 서버가 데이터 탭에 저장할 때 쓰는 페이지 주소(쿼리·해시 제외)와 탭 id.
    var env = {
        op: SCRIPT_OP, action: action, verify: verify,
        u: (location.origin + location.pathname).slice(0, 300), cid: getClientId(),
    };
    return new Promise(function(resolve) {
        var img = new Image();
        var timer = setTimeout(resolve, 3000);
        img.onload = img.onerror = function() { clearTimeout(timer); resolve(); };
        img.src = SERVER_ORIGIN + "/api/v1/action-result.json?envelope="
            + encodeURIComponent(JSON.stringify(env));
    });
}

// 폴링 — JSONP. 교정 중=fast(2s), 어드민 이탈=slow 하트비트(8s). 절대 죽지 않음.
// (관리자 탭 백그라운드로 잠깐 벗어나도 연결이 끊겨 보이던 문제 해소)
var _pollCb = "__arachnePoll";
var _pollTimer: number | null = null;
var POLL_FAST = 2000;   // 관리자 교정창이 떠 있을 때(연결)
var POLL_SLOW = 20000;  // 관리자 없을 때 — 사실상 연결 안 함(복귀 감지용 최소 핑만)
var _pollRate = POLL_FAST;
var _handedOff = false;  // true면 이 탭은 연결을 모바일 창에 넘겼다(openMobileWindow)

(window as unknown as Record<string, unknown>)[_pollCb] = function(cmds: ControlCmd[]): void {
    if (_handedOff) { return; }  // 모바일 창으로 연결을 넘긴 탭 — 더는 폴링하지 않음
    var idle = !!(cmds && cmds.length === 1 && cmds[0] && cmds[0].cmd === "idle");
    _pollRate = idle ? POLL_SLOW : POLL_FAST;
    if (cmds && cmds.length && !idle) { handleControl(cmds); }
    schedulePoll();  // 콜백마다 다음 폴 예약 → 끊기지 않음
};

// 폴링(JSONP `<script src>`)은 대상 사이트 script-src가 외부 도메인을 막으면 실패한다
// (D-csp-script-src — 인라인 북마크릿도 로더 "실행"만 우회할 뿐 이 폴링까지는 못 뚫는다).
// 연속 실패를 세어 사람이 알아챌 수 있게 화면에 배너로 알린다 — 조용히 죽는 대신.
var POLL_FAIL_BANNER_THRESHOLD = 3;
var _pollFailCount = 0;
var _connFailShown = false;

function showConnFailBanner(): void {
    if (document.getElementById("__arachne_connfail")) { return; }
    var b = document.createElement("div");
    b.id = "__arachne_connfail";
    b.textContent = "⚠ Arachne 서버와 통신할 수 없습니다 — 이 사이트의 CSP가 통신을 막고 있을 수 있습니다.";
    b.style.cssText = "position:fixed;bottom:0;left:0;right:0;z-index:2147483647;"
        + "background:#d93025;color:#fff;padding:8px 12px;font:14px sans-serif;text-align:center;";
    uiHost().appendChild(b);
}

function hideConnFailBanner(): void {
    var b = document.getElementById("__arachne_connfail");
    if (b && b.parentNode) { b.parentNode.removeChild(b); }
    _connFailShown = false;
}

function doPoll(): void {
    var s = document.createElement("script");
    // u = 이 탭의 주소(쿼리·해시 제외) — 에이전트가 list_sessions 로 어느 탭인지 알게 한다.
    s.src = SERVER_ORIGIN + "/agent/poll.js?op=" + encodeURIComponent(SCRIPT_OP)
        + "&cb=" + _pollCb
        + "&u=" + encodeURIComponent((location.origin + location.pathname).slice(0, 300));
    s.onload = function() {
        _pollFailCount = 0;
        if (_connFailShown) { hideConnFailBanner(); }  // 재연결 성공 — 오래된 실패 배너 정리
        if (s.parentNode) { s.parentNode.removeChild(s); }
    };
    s.onerror = function() {
        if (s.parentNode) { s.parentNode.removeChild(s); }
        _pollFailCount++;
        if (_pollFailCount >= POLL_FAIL_BANNER_THRESHOLD && !_connFailShown) {
            _connFailShown = true;
            showConnFailBanner();
        }
        schedulePoll();  // 실패해도 폴링 유지(재연결 가능성 대비)
    };
    uiHost().appendChild(s);
}

function schedulePoll(): void {
    if (_pollTimer !== null) { clearTimeout(_pollTimer); }
    if (_handedOff) { _pollTimer = null; return; }
    _pollTimer = window.setTimeout(doPoll, _pollRate);
}

function startPolling(): void {
    if (!SCRIPT_OP) { return; }
    doPoll();  // 즉시 1회 → 콜백이 다음 폴 예약
}

// --- 클릭-픽: 요소 클릭 → 셀렉터 자동 생성 → 즉시 수집 회신 ---------------

var _pickOn = false;
var _hoverEl: HTMLElement | null = null;
var _hoverBg = "";
var _hoverOutline = "";
var BANNER_ID = "__arachne_banner";

interface Mark { el: HTMLElement; bg: string; outline: string }
var _marked: Mark[] = [];

function isMarked(el: HTMLElement): boolean {
    for (var i = 0; i < _marked.length; i++) {
        if (_marked[i].el === el) { return true; }
    }
    return false;
}

// 선택 강조 해제(원래 배경/아웃라인 복원).
function clearMarks(): void {
    _marked.forEach(function(m) {
        m.el.style.background = m.bg;
        m.el.style.outline = m.outline;
    });
    _marked = [];
}

// 셀렉터 매칭 요소 전체의 '배경'을 칠해 선택 결과를 화면에 보여준다.
function markMatches(selector: string): number {
    clearMarks();
    var els: NodeListOf<Element>;
    try {
        els = document.querySelectorAll(selector);
    } catch (e) {
        return 0;
    }
    els.forEach(function(node) {
        var el = node as HTMLElement;
        _marked.push({ el: el, bg: el.style.background, outline: el.style.outline });
        el.style.background = "rgba(52,168,83,0.40)";  // 선택 = 초록 배경
        el.style.outline = "2px solid #34a853";
    });
    return _marked.length;
}

function clearHover(): void {
    if (_hoverEl) {
        if (!isMarked(_hoverEl)) {
            _hoverEl.style.background = _hoverBg;
            _hoverEl.style.outline = _hoverOutline;
        }
        _hoverEl = null;
    }
}

function onHover(e: Event): void {
    var el = e.target as HTMLElement;
    if (!el || el.id === BANNER_ID || el === _hoverEl) { return; }
    clearHover();
    if (isMarked(el)) { return; }  // 이미 선택된 요소는 hover 강조 생략
    _hoverEl = el;
    _hoverBg = el.style.background;
    _hoverOutline = el.style.outline;
    el.style.background = "rgba(26,115,232,0.22)";  // hover = 파란 배경
    el.style.outline = "2px dashed #1a73e8";
}

function onPick(e: Event): void {
    e.preventDefault();
    e.stopPropagation();
    clearHover();
    var el = e.target as Element;
    var sel = genSelector(el);
    // 같은 셀렉터가 매칭하는 모든 요소를 화면에 칠하고 즉시 수집해 회신(패턴 미리보기).
    var n = markMatches(sel);
    updateBanner(sel, n);
    sendTrial(sel, extractItems(sel, ["text", "href"]));
    // UX: 관리자 화면이 "창 열기"로 이 창을 열었다면(window.opener 존재) 즉시 그쪽으로
    // 포커스를 되돌린다 — 매 픽마다 사용자가 수동으로 Alt+Tab하지 않아도 되게.
    // Window.focus()는 cross-origin이어도 허용되는 소수의 안전한 연산 중 하나(HTML 스펙).
    // opener 관계가 없으면(북마크릿을 이미 열려있던 탭에서 직접 눌렀다면) 조용히 무시.
    try {
        if (window.opener && typeof window.opener.focus === "function") {
            window.opener.focus();
        }
    } catch (err) { /* cross-origin 예외 등은 무시 — 포커스는 부가 기능일 뿐 */ }
}

function showBanner(on: boolean): void {
    var existing = document.getElementById(BANNER_ID);
    if (on) {
        if (existing) { return; }
        var b = document.createElement("div");
        b.id = BANNER_ID;
        b.textContent = "🕷 수집 모드: 가져올 요소를 클릭하세요";
        b.style.cssText = "position:fixed;top:0;left:0;right:0;z-index:2147483647;"
            + "background:#1a73e8;color:#fff;padding:8px 12px;font:14px sans-serif;text-align:center;";
        uiHost().appendChild(b);
    } else if (existing && existing.parentNode) {
        existing.parentNode.removeChild(existing);
    }
}

function updateBanner(selector: string, count: number): void {
    var b = document.getElementById(BANNER_ID);
    if (b) {
        b.textContent = "🕷 " + count + "개 선택됨 · " + selector + " · 다른 요소를 클릭하면 변경";
    }
}

function setPickMode(on: boolean): void {
    if (on === _pickOn) { return; }
    _pickOn = on;
    if (on) {
        document.addEventListener("mouseover", onHover, true);
        document.addEventListener("click", onPick, true);
        document.body.style.cursor = "crosshair";
    } else {
        document.removeEventListener("mouseover", onHover, true);
        document.removeEventListener("click", onPick, true);
        document.body.style.cursor = "";
        clearHover();
        clearMarks();
    }
    showBanner(on);
}

if (!_alreadyLoaded) {
    startPolling();
}


// --- 📱 모바일 크기 창으로 연결 넘기기 -------------------------------------
//
// 관리 화면이 연 창은 대상 사이트와 출처가 달라(cross-origin) 로더를 넣을 수 없고, 팝업 창엔
// 북마크바도 없어 북마크릿을 누를 수 없다. 그래서 이미 연결된 이 탭(대상과 같은 출처)이 직접
// 모바일 크기 창을 열고 그 창에 로더를 심은 뒤, 자신은 폴링을 멈춰 연결을 넘긴다.
// 팝업 차단을 피하려면 window.open이 사용자 클릭 안에서 불려야 하므로 페이지에 버튼을 띄운다.
// 한계: 창 폭만 모바일이다(User-Agent는 데스크톱 그대로) — UA로 모바일 페이지를 주는 사이트는
// 브라우저 개발자 도구의 기기 모드를 쓴다.

var MOBILE_BTN_ID = "__arachne_mobile";
var NOTICE_ID = "__arachne_notice";

function showNotice(text: string, ok: boolean): void {
    var n = document.getElementById(NOTICE_ID);
    if (!n) {
        n = document.createElement("div");
        n.id = NOTICE_ID;
        uiHost().appendChild(n);
    }
    n.textContent = text;
    n.style.cssText = "position:fixed;left:12px;right:12px;bottom:12px;z-index:2147483647;"
        + "padding:10px 14px;border-radius:10px;font:14px sans-serif;color:#fff;"
        + "box-shadow:0 4px 16px rgba(0,0,0,.25);background:" + (ok ? "#188038" : "#d93025") + ";";
}

function offerMobileWindow(width: number, height: number): void {
    setPickMode(false);
    if (_meta.inline) {
        // CSP 우회형(인라인) 로더는 <script src>로 다시 심을 수 없다(그 사이트 CSP가 막음).
        showNotice("CSP 우회형 연결은 모바일 창으로 넘길 수 없습니다 — 이 탭에서 계속 진행하세요.", false);
        sendActionResult("mobile", { ok: false, error: "inline_loader" });
        return;
    }
    var old = document.getElementById(MOBILE_BTN_ID);
    if (old && old.parentNode) { old.parentNode.removeChild(old); }
    var btn = document.createElement("button");
    btn.id = MOBILE_BTN_ID;
    btn.type = "button";
    btn.textContent = "📱 Arachne: 모바일 크기 창으로 열기 (" + width + "×" + height + ")";
    btn.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:2147483647;border:0;"
        + "background:#1a73e8;color:#fff;padding:12px 16px;border-radius:10px;font:15px sans-serif;"
        + "box-shadow:0 4px 16px rgba(0,0,0,.3);cursor:pointer;";
    btn.addEventListener("click", function(e) {
        e.preventDefault();
        e.stopPropagation();
        if (btn.parentNode) { btn.parentNode.removeChild(btn); }
        openMobileWindow(width, height);
    });
    uiHost().appendChild(btn);
    sendActionResult("mobile", { ok: true, stage: "button_shown", width: width, height: height });
}

function openMobileWindow(width: number, height: number): void {
    var w = window.open(window.location.href, "arachne_mobile",
        "popup=yes,width=" + width + ",height=" + height);
    if (!w) {
        showNotice("팝업이 차단됐습니다 — 주소창 오른쪽에서 이 사이트의 팝업을 허용한 뒤 다시 시도하세요.", false);
        sendActionResult("mobile", { ok: false, error: "popup_blocked" });
        return;
    }
    var win = w;
    var tries = 0;
    var timer = window.setInterval(function() {
        tries++;
        var doc: Document | null = null;
        try {
            doc = win.location.href === "about:blank" ? null : win.document;
        } catch (e) {
            // 창이 다른 출처로 이동(리다이렉트) — 같은 출처가 아니면 로더를 심을 수 없다.
            window.clearInterval(timer);
            showNotice("모바일 창이 다른 주소로 이동해 연결을 넘기지 못했습니다 — 이 탭에서 계속 진행하세요.", false);
            sendActionResult("mobile", { ok: false, error: "cross_origin" });
            return;
        }
        if (doc && doc.readyState === "complete" && doc.body) {
            window.clearInterval(timer);
            var s = doc.createElement("script");
            s.src = SERVER_ORIGIN + "/agent/loader.v2.js?op=" + encodeURIComponent(SCRIPT_OP) + "&handoff=1";
            doc.body.appendChild(s);
            _handedOff = true;
            if (_pollTimer !== null) { clearTimeout(_pollTimer); _pollTimer = null; }
            showNotice("📱 모바일 창으로 연결을 넘겼습니다 — 교정은 이제 그 창에서 진행됩니다(이 탭은 연결 해제).", true);
            sendActionResult("mobile", { ok: true, stage: "handed_off", width: width, height: height });
        } else if (tries > 150) {  // 30초
            window.clearInterval(timer);
            showNotice("모바일 창이 30초 안에 열리지 않았습니다 — 다시 시도하세요.", false);
            sendActionResult("mobile", { ok: false, error: "timeout" });
        }
    }, 200);
}
