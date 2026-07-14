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
import type { Item } from "./dom_utils";

// ---------------------------------------------------------------------------
// op / 서버오리진 — 자기 <script src>에서 파싱 (서버 템플릿 주입 안 함)
// ---------------------------------------------------------------------------

function resolveScriptMeta(): { origin: string; op: string; allowScript: boolean } {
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
    try {
        if (src) { allow = new URL(src).searchParams.get("allowScript") === "1"; }
    } catch (e) { /* 파싱 실패 = 비활성 유지 */ }
    return { origin: meta.origin, op: meta.op, allowScript: allow };
}

var _meta = resolveScriptMeta();
var SERVER_ORIGIN: string = _meta.origin;
var SCRIPT_OP: string = _meta.op;
var ALLOW_SCRIPT: boolean = _meta.allowScript;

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
    s.src = SERVER_ORIGIN + "/api/v1/sync.js?op=" + encodeURIComponent(SCRIPT_OP)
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

if (!_alreadyLoaded) {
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

interface ActionSpec {
    action: string;
    selector?: string;
    to?: string | null;
    by?: number | null;
    ms?: number | null;
    until?: string | null;
    fields?: string[];
    from_sel?: string | null;
    to_sel?: string | null;
    url?: string;
    wait_ms?: number;
    urls?: string[];
    dwell_ms?: number;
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
        }
    });
}

// MutationObserver로 ms 동안의 DOM 변화 수를 센다(행위 검증).
function observeMutations(ms: number, done: (count: number) => void): void {
    var count = 0;
    var obs = new MutationObserver(function(muts) { count += muts.length; });
    obs.observe(document.body, { childList: true, subtree: true, attributes: true });
    setTimeout(function() { obs.disconnect(); done(count); }, ms);
}

function nodeCount(): number {
    return document.getElementsByTagName("*").length;
}

// 타입 액션 실행 + 행위 검증 회신(specs/17 §2~3).
function executeAction(spec: ActionSpec): void {
    var a = spec.action;
    if (a === "click" && spec.selector) {
        var els = document.querySelectorAll(spec.selector);
        var found = els.length;
        observeMutations(400, function(delta) {
            sendActionResult("click", { found: found, dom_delta: delta });
        });
        if (found > 0) { (els[0] as HTMLElement).click(); }
    } else if (a === "scroll") {
        var before = nodeCount();
        if (spec.to === "bottom") {
            window.scrollTo(0, document.body.scrollHeight);
        } else if (spec.to) {
            var t = document.querySelector(spec.to);
            if (t) { t.scrollIntoView(); }
        } else if (spec.by) {
            window.scrollBy(0, spec.by);
        }
        setTimeout(function() {
            sendActionResult("scroll", { scroll_delta: window.scrollY, new_nodes: nodeCount() - before });
        }, 500);
    } else if (a === "hover" && spec.selector) {
        var hel = document.querySelector(spec.selector);
        var cbefore = hel ? hel.childElementCount : 0;
        if (hel) { hel.dispatchEvent(new MouseEvent("mouseover", { bubbles: true })); }
        setTimeout(function() {
            var cafter = hel ? hel.childElementCount : 0;
            sendActionResult("hover", { found: hel ? 1 : 0, child_delta: cafter - cbefore });
        }, 300);
    } else if (a === "wait") {
        if (spec.until) {
            var sel = spec.until;
            var tries = 0;
            var iv = setInterval(function() {
                tries++;
                if (document.querySelector(sel) || tries > 40) {
                    clearInterval(iv);
                    sendActionResult("wait", { satisfied: !!document.querySelector(sel) });
                }
            }, 100);
        } else {
            setTimeout(function() { sendActionResult("wait", { satisfied: true }); }, spec.ms || 200);
        }
    } else if (a === "drag") {
        executeDrag(spec);
    } else if (a === "swipe" && spec.selector) {
        executeSwipe(spec);
    } else if (a === "extract" && spec.selector) {
        var matched = document.querySelectorAll(spec.selector).length;  // 요소 수(행위 검증 지표)
        var items = extractItems(spec.selector, spec.fields || ["text", "href"]);
        markMatches(spec.selector);
        sendActionResult("extract", { count: matched, items: items.length, sample: items.slice(0, 40) });
    } else if (a === "frame_extract" && spec.selector && spec.url) {
        executeFrameExtract(spec);
    } else if (a === "frame_tour" && spec.selector && spec.urls && spec.urls.length) {
        executeFrameTour(spec);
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
                ok: true, total: urls.length, done: results.length, results: results.slice(0, 40),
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

function sendActionResult(action: string, verify: Record<string, unknown>): void {
    var env = { op: SCRIPT_OP, action: action, verify: verify };
    var img = new Image();
    img.src = SERVER_ORIGIN + "/api/v1/action-result.json?envelope="
        + encodeURIComponent(JSON.stringify(env));
}

// 폴링 — JSONP. 교정 중=fast(2s), 어드민 이탈=slow 하트비트(8s). 절대 죽지 않음.
// (관리자 탭 백그라운드로 잠깐 벗어나도 연결이 끊겨 보이던 문제 해소)
var _pollCb = "__arachnePoll";
var _pollTimer: number | null = null;
var POLL_FAST = 2000;   // 관리자 교정창이 떠 있을 때(연결)
var POLL_SLOW = 20000;  // 관리자 없을 때 — 사실상 연결 안 함(복귀 감지용 최소 핑만)
var _pollRate = POLL_FAST;

(window as unknown as Record<string, unknown>)[_pollCb] = function(cmds: ControlCmd[]): void {
    var idle = !!(cmds && cmds.length === 1 && cmds[0] && cmds[0].cmd === "idle");
    _pollRate = idle ? POLL_SLOW : POLL_FAST;
    if (cmds && cmds.length && !idle) { handleControl(cmds); }
    schedulePoll();  // 콜백마다 다음 폴 예약 → 끊기지 않음
};

function doPoll(): void {
    var s = document.createElement("script");
    s.src = SERVER_ORIGIN + "/agent/poll.js?op=" + encodeURIComponent(SCRIPT_OP)
        + "&cb=" + _pollCb;
    s.onload = function() {
        if (s.parentNode) { s.parentNode.removeChild(s); }
    };
    s.onerror = function() {
        if (s.parentNode) { s.parentNode.removeChild(s); }
        schedulePoll();  // 실패해도 폴링 유지
    };
    uiHost().appendChild(s);
}

function schedulePoll(): void {
    if (_pollTimer !== null) { clearTimeout(_pollTimer); }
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
