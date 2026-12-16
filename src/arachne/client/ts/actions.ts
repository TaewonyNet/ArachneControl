/**
 * 타입 액션(click·scroll·hover·wait·type·extract·observe)의 실행과 행위 검증값 계산.
 *
 * 로더(loader.ts)에서 떼어 낸 부분 — 전송(비콘)·하이라이트 같은 로더 상태를 모르고, 문서·창·시간을
 * `ActionEnv` 로 받아 검증값을 Promise 로 돌려준다. 그래서 브라우저 없이(bun test + happy-dom)
 * 실제 튜토리얼 상점(shop.html)을 띄워 그대로 검사할 수 있다.
 * 브라우저 전용 액션(drag·swipe·fetch_image·frame_*·read_clipboard)은 로더에 남는다.
 */
import { extractItems, summarizePage } from "./dom_utils";

export interface ActionSpec {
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
    text?: string;
    submit?: boolean;
    last?: boolean;
}

export type Verify = Record<string, unknown>;

export interface ActionEnv {
    doc: Document;
    win: Window & typeof globalThis;
    /** ms 뒤에 풀리는 Promise. 테스트는 가짜 시계를 넣을 수 있다. */
    sleep(ms: number): Promise<void>;
}

/** 실제 브라우저 환경. */
export function browserEnv(): ActionEnv {
    return {
        doc: document,
        win: window as Window & typeof globalThis,
        sleep: function(ms: number) { return new Promise(function(r) { setTimeout(r, ms); }); },
    };
}

// wait until: 100ms 간격 최대 40회(약 4초).
export const WAIT_UNTIL_STEP_MS = 100;
export const WAIT_UNTIL_TRIES = 40;
// extract 결과로 보내는(=저장되는) 값 수 상한. 넘으면 verify.items(전체 수)와 차이로 잘림을 알 수 있다.
export const EXTRACT_MAX_VALUES = 200;

// input/textarea에 텍스트를 채운다. React 등 프레임워크의 controlled input은
// el.value = text만으로는 내부 상태가 갱신되지 않으므로, 네이티브 프로토타입의
// value setter를 직접 호출한 뒤 input 이벤트를 디스패치해 프레임워크가 감지하게 한다.
export function setNativeValue(env: ActionEnv, el: HTMLInputElement | HTMLTextAreaElement, text: string): void {
    var proto = el.tagName === "TEXTAREA" ? env.win.HTMLTextAreaElement.prototype : env.win.HTMLInputElement.prototype;
    var desc = Object.getOwnPropertyDescriptor(proto, "value");
    if (desc && desc.set) {
        desc.set.call(el, text);
    } else {
        el.value = text;
    }
    el.dispatchEvent(new env.win.Event("input", { bubbles: true }));
    el.dispatchEvent(new env.win.Event("change", { bubbles: true }));
}

// contenteditable 요소(일부 채팅 UI)에 텍스트를 채운다.
export function setContentEditableValue(env: ActionEnv, el: HTMLElement, text: string): void {
    el.focus();
    var sel = env.win.getSelection();
    if (sel) {
        var range = env.doc.createRange();
        range.selectNodeContents(el);
        sel.removeAllRanges();
        sel.addRange(range);
    }
    var inserted = typeof env.doc.execCommand === "function" && env.doc.execCommand("insertText", false, text);
    if (!inserted) {
        el.textContent = text;
        el.dispatchEvent(new env.win.InputEvent("input", { bubbles: true, inputType: "insertText", data: text }));
    }
}

// Enter 키 이벤트(keydown/keypress/keyup)를 대상 요소에 디스패치(채팅형 UI 전송 트리거).
export function dispatchEnterKey(env: ActionEnv, el: HTMLElement): void {
    ["keydown", "keypress", "keyup"].forEach(function(type) {
        el.dispatchEvent(new env.win.KeyboardEvent(type, {
            key: "Enter", code: "Enter", bubbles: true, cancelable: true,
        }));
    });
}

// ms 동안의 DOM 변화 수를 센다(행위 검증).
export function countMutations(env: ActionEnv, ms: number): Promise<number> {
    var count = 0;
    var obs = new env.win.MutationObserver(function(muts) { count += muts.length; });
    obs.observe(env.doc.body, { childList: true, subtree: true, attributes: true });
    return env.sleep(ms).then(function() { obs.disconnect(); return count; });
}

function nodeCount(env: ActionEnv): number {
    return env.doc.getElementsByTagName("*").length;
}

/** 이 모듈이 처리하는 액션인가. */
export function isCoreAction(spec: ActionSpec): boolean {
    var a = spec.action;
    if (a === "scroll" || a === "wait" || a === "observe") { return true; }
    return !!spec.selector && (a === "click" || a === "hover" || a === "type" || a === "extract");
}

/**
 * 액션을 실행하고 행위 검증값을 돌려준다(specs/17 §2~3). 처리하지 않는 액션이면 null.
 * 검증값 키는 서버·MCP 가 읽는 계약이다 — 바꾸면 tests 와 docs/specs/17 도 같이 바꾼다.
 */
export function runCoreAction(spec: ActionSpec, env: ActionEnv): Promise<Verify> | null {
    if (!isCoreAction(spec)) { return null; }
    var a = spec.action;
    var doc = env.doc;
    var selector = spec.selector || "";

    if (a === "click") {
        var els = doc.querySelectorAll(selector);
        var found = els.length;
        var counting = countMutations(env, 400);
        if (found > 0) { (els[0] as HTMLElement).click(); }
        return counting.then(function(delta) { return { found: found, dom_delta: delta }; });
    }
    if (a === "scroll") {
        var before = nodeCount(env);
        if (spec.to === "bottom") {
            env.win.scrollTo(0, doc.body.scrollHeight);
        } else if (spec.to) {
            var t = doc.querySelector(spec.to);
            if (t) { t.scrollIntoView(); }
        } else if (spec.by) {
            env.win.scrollBy(0, spec.by);
        }
        return env.sleep(500).then(function() {
            return { scroll_delta: env.win.scrollY, new_nodes: nodeCount(env) - before };
        });
    }
    if (a === "hover") {
        var hel = doc.querySelector(selector);
        var cbefore = hel ? hel.childElementCount : 0;
        if (hel) { hel.dispatchEvent(new env.win.MouseEvent("mouseover", { bubbles: true })); }
        return env.sleep(300).then(function() {
            var cafter = hel ? hel.childElementCount : 0;
            return { found: hel ? 1 : 0, child_delta: cafter - cbefore };
        });
    }
    if (a === "wait") {
        if (spec.until) {
            var until = spec.until;
            var tries = 0;
            var poll = function(): Promise<Verify> {
                return env.sleep(WAIT_UNTIL_STEP_MS).then(function() {
                    tries++;
                    if (doc.querySelector(until) || tries > WAIT_UNTIL_TRIES) {
                        return { satisfied: !!doc.querySelector(until) };
                    }
                    return poll();
                });
            };
            return poll();
        }
        return env.sleep(spec.ms || 200).then(function() { return { satisfied: true }; });
    }
    if (a === "type") {
        var tel = doc.querySelector(selector) as HTMLElement | null;
        var text = spec.text || "";
        var filled = false;
        if (tel && (tel.tagName === "INPUT" || tel.tagName === "TEXTAREA")) {
            setNativeValue(env, tel as HTMLInputElement | HTMLTextAreaElement, text);
            filled = true;
        } else if (tel && tel.isContentEditable) {
            setContentEditableValue(env, tel, text);
            filled = true;
        }
        var submit = !!(filled && spec.submit);
        if (!submit) {
            return env.sleep(200).then(function() { return { found: filled ? 1 : 0, submitted: false }; });
        }
        // 입력 이벤트 처리 후 Enter를 보낸다 — 즉시 디스패치하면 프레임워크(React 등)가
        // 아직 "전송 가능" 상태로 갱신하기 전이라 Enter가 무시되는 앱이 있다(실측: Grok
        // 웹의 Tiptap/ProseMirror 에디터에서 재현). 다음 프레임 이후로 지연시켜 프레임워크의
        // 상태 갱신을 기다린다.
        return env.sleep(150).then(function() {
            dispatchEnterKey(env, tel as HTMLElement);
            return env.sleep(200);
        }).then(function() { return { found: 1, submitted: true }; });
    }
    if (a === "extract") {
        var matched = doc.querySelectorAll(selector).length;  // 요소 수(행위 검증 지표)
        var items = extractItems(selector, spec.fields || ["text", "href"], doc);
        // 서버가 이 sample 을 데이터 탭에 저장한다. GET 비콘 주소 길이(~65KB) 안에서 넉넉히 200값.
        return Promise.resolve({ count: matched, items: items.length, sample: items.slice(0, EXTRACT_MAX_VALUES) });
    }
    // observe
    return Promise.resolve(summarizePage(doc) as unknown as Verify);
}

/**
 * 액션을 받은 순서대로 하나씩 실행하는 실행기. 앞 액션의 검증이 끝나야 다음 액션을 시작한다.
 *
 * 폴링 한 번에 여러 액션(전체 재생의 click → wait → extract)이 함께 올 수 있다. 각자 바로 시작하면
 * extract 가 더보기 로딩 전에 돌고, 늦게 끝난 wait 의 결과가 extract 결과를 덮었다(튜토리얼 실주행에서 재현).
 * 이 모듈이 맡지 않는 액션(drag 등)은 other 로 넘기고 바로 다음으로 간다(기존 동작).
 * 반환값은 이 액션까지 끝나면 풀리는 Promise(테스트용). 한 액션이 실패해도 뒤 액션은 계속 돈다.
 */
export function createActionRunner(
    env: ActionEnv,
    onResult: (spec: ActionSpec, verify: Verify) => Promise<void> | void,
    other: (spec: ActionSpec) => void,
): (spec: ActionSpec) => Promise<void> {
    var chain: Promise<void> = Promise.resolve();
    return function(spec: ActionSpec): Promise<void> {
        chain = chain.then(function() {
            var p = runCoreAction(spec, env);
            if (!p) { other(spec); return; }
            // onResult 가 Promise 를 주면(결과 전송 완료) 그것까지 기다린다 — 결과 비콘이 거의 동시에 나가면
            // 서버에 순서가 뒤바뀌어 도착해 앞 액션 결과가 뒤 결과를 덮었다(병렬 부하에서 재현).
            return p.then(function(verify) { return onResult(spec, verify); });
        }).catch(function() { /* 한 액션의 예외가 뒤 액션을 막지 않게 */ });
        return chain;
    };
}
