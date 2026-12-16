/**
 * DOM 추출 유틸 (loader에서 분리 — 단위테스트 가능한 순수 로직).
 *
 * genSelector: 요소 1개 → '같은 패턴 전체'를 잡는 일반화 셀렉터(제한된 Element API만 사용 →
 *              가짜 엘리먼트로 의존성 없이 bun test 가능).
 * extractItems: 셀렉터 매칭 요소들에서 필드 추출(전역 document 사용 — 브라우저/E2E에서 검증).
 */

export interface Item {
    field: string;
    value: string | null;
}

// 클릭 1회 → '같은 패턴 전체'를 잡는 일반화 셀렉터(리스트 수집 친화).
// nth-of-type 같은 위치 한정 없이 tag(+class) 경로만 → 형제 요소들도 함께 매칭.
export function genSelector(el: Element): string {
    if (el.id) { return "#" + el.id; }
    var parts: string[] = [];
    var cur: Element | null = el;
    while (cur && cur.nodeType === 1 && parts.length < 3) {
        var tag = cur.tagName.toLowerCase();
        if (tag === "html" || tag === "body") { break; }
        var clsAttr = (cur.getAttribute("class") || "").trim();
        var cls = clsAttr ? clsAttr.split(/\s+/)[0] : "";
        if (cls) {
            parts.unshift(tag + "." + cls);
            break;  // 클래스 발견 → 충분히 구체적(보통 패턴 단위)
        }
        parts.unshift(tag);
        cur = cur.parentElement;
    }
    return parts.join(" > ");
}

// 자기 <script src>에서 서버 origin + op 토큰을 파싱(URL만 사용 → DOM 불필요·테스트 가능).
export function parseScriptSrc(src: string, fallbackOrigin: string): { origin: string; op: string } {
    var origin = fallbackOrigin;
    var op = "";
    if (src) {
        try {
            var u = new URL(src);
            origin = u.origin;
            op = u.searchParams.get("op") || "";
        } catch (e) {
            // 파싱 실패 시 폴백 유지
        }
    }
    return { origin: origin, op: op };
}

// 스와이프 방향 → 스크롤 벡터(순수 계산).
export function swipeVector(direction: string, distance: number): { dx: number; dy: number } {
    return {
        dx: direction === "left" ? distance : direction === "right" ? -distance : 0,
        dy: direction === "up" ? distance : direction === "down" ? -distance : 0,
    };
}

// root 미지정 시 전역 document. frame_extract는 iframe의 contentDocument를 root로 넘겨
// 동일 추출 로직을 그대로 재사용한다(신규 추출 로직 아님, specs/22).
export function extractItems(selector: string, fields: string[], root?: Document | Element): Item[] {
    var results: Item[] = [];
    var scope: Document | Element = root || document;
    var elements = scope.querySelectorAll(selector);
    elements.forEach(function(el) {
        fields.forEach(function(field) {
            var value: string | null = null;
            if (field === "text") {
                value = (el as HTMLElement).innerText || el.textContent || null;
            } else if (field === "href") {
                value = (el as HTMLAnchorElement).href || null;
            } else if (field === "value") {
                value = (el as HTMLInputElement).value || null;
            } else if (field === "img_loaded") {
                // el 자신이 img가 아니면 하위 첫 img 기준(예: fetch_image 대상 컨테이너).
                // 실측: Grok 이미지 생성 응답은 <img>가 DOM에 먼저 삽입되고 바이트 로드가
                // 나중에 끝난다 — 텍스트 안정성만으로는 "생성 시작 직전"과 "완료"를 구분 못한다
                // (같은 문구가 반복됨). complete && naturalWidth>0로 실제 로드 완료를 본다.
                var imgEl = (el.tagName === "IMG" ? el : el.querySelector("img")) as HTMLImageElement | null;
                value = imgEl && imgEl.complete && imgEl.naturalWidth > 0 ? "1" : "0";
            } else {
                value = el.getAttribute(field);
            }
            results.push({ field: field, value: value });
        });
    });
    return results;
}

// --- observe: 에이전트용 페이지 구조 요약 ----------------------------------
// 에이전트는 DOM 을 못 본다. 반복 요소 묶음(목록 후보)·버튼·입력칸을 셀렉터와 함께 돌려줘
// 그 셀렉터를 그대로 click/extract 에 쓰게 한다. 결과는 GET 비콘으로 가므로 작게 자른다.

export interface ObservedGroup { selector: string; count: number; sample: string[] }
export interface ObservedControl { selector: string; matches: number; text: string }
export interface ObservedInput { selector: string; type: string; name: string; placeholder: string }
export interface PageSummary {
    title: string;
    url: string;
    headings: string[];
    lists: ObservedGroup[];
    buttons: ObservedControl[];
    inputs: ObservedInput[];
    links: number;
}

var CLASS_TOKEN = /^[A-Za-z_-][A-Za-z0-9_-]*$/;

export function shortText(el: Element, max: number): string {
    var raw = (el as HTMLElement).innerText || el.textContent || "";
    var t = raw.replace(/\s+/g, " ").trim();
    return t.length > max ? t.slice(0, max) + "…" : t;
}

function isArachneUi(el: Element): boolean {
    var cur: Element | null = el;
    while (cur) {
        if (cur.id && cur.id.indexOf("__arachne") === 0) { return true; }
        cur = cur.parentElement;
    }
    return false;
}

function controlSelector(el: Element): string {
    if (el.id && CLASS_TOKEN.test(el.id)) { return "#" + el.id; }
    return genSelector(el);
}

export function summarizePage(doc: Document): PageSummary {
    var body = doc.body;
    var groups: Record<string, ObservedGroup> = {};
    var order: string[] = [];
    if (body) {
        body.querySelectorAll("[class]").forEach(function(el) {
            if (isArachneUi(el)) { return; }
            var cls = ((el.getAttribute("class") || "").trim().split(/\s+/)[0]) || "";
            if (!CLASS_TOKEN.test(cls)) { return; }
            var key = el.tagName.toLowerCase() + "." + cls;
            var g = groups[key];
            if (!g) { g = groups[key] = { selector: key, count: 0, sample: [] }; order.push(key); }
            g.count++;
            if (g.sample.length < 3) {
                var t = shortText(el, 60);
                if (t) { g.sample.push(t); }
            }
        });
    }
    var lists = order.map(function(k) { return groups[k]; })
        .filter(function(g) { return g.count >= 3 && g.sample.length > 0; })
        .sort(function(a, b) { return b.count - a.count; })
        .slice(0, 8);

    var buttons: ObservedControl[] = [];
    doc.querySelectorAll("button, [role=button], input[type=submit], input[type=button]").forEach(function(el) {
        if (buttons.length >= 12 || isArachneUi(el)) { return; }
        var sel = controlSelector(el);
        var text = shortText(el, 40) || (el.getAttribute("value") || el.getAttribute("aria-label") || "");
        buttons.push({ selector: sel, matches: doc.querySelectorAll(sel).length, text: text });
    });

    var inputs: ObservedInput[] = [];
    doc.querySelectorAll("input:not([type=hidden]):not([type=submit]):not([type=button]), textarea, select")
        .forEach(function(el) {
            if (inputs.length >= 8 || isArachneUi(el)) { return; }
            inputs.push({
                selector: controlSelector(el),
                type: (el.getAttribute("type") || el.tagName.toLowerCase()),
                name: el.getAttribute("name") || "",
                placeholder: el.getAttribute("placeholder") || "",
            });
        });

    var headings: string[] = [];
    doc.querySelectorAll("h1, h2, h3").forEach(function(el) {
        if (headings.length < 6 && !isArachneUi(el)) {
            var t = shortText(el, 60);
            if (t) { headings.push(t); }
        }
    });

    var loc = doc.location;
    return {
        title: shortText({ innerText: doc.title } as unknown as Element, 80),
        url: loc ? loc.origin + loc.pathname : "",
        headings: headings,
        lists: lists,
        buttons: buttons,
        inputs: inputs,
        links: doc.querySelectorAll("a[href]").length,
    };
}
