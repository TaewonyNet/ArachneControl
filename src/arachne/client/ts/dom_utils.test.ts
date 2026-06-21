/**
 * GT-domsel — genSelector 단위테스트 (bun test, 의존성 없음).
 *
 * genSelector는 제한된 Element API만 쓰므로 가짜 엘리먼트 그래프로 검증한다.
 * (브라우저/DOM 라이브러리 불필요 — dev/CI에서 bun test로 실행.)
 */
import { expect, test } from "bun:test";
import { genSelector, parseScriptSrc, swipeVector } from "./dom_utils";

test("GT-domsel: parseScriptSrc가 src에서 origin·op 파싱", () => {
    const r = parseScriptSrc("https://127.0.0.1:8443/agent/loader.v2.js?op=op_abc", "https://fallback");
    expect(r.origin).toBe("https://127.0.0.1:8443");
    expect(r.op).toBe("op_abc");
});

test("GT-domsel: parseScriptSrc op 없으면 빈 문자열, 잘못된 src면 폴백 origin", () => {
    expect(parseScriptSrc("https://x.com/a.js", "https://fb").op).toBe("");
    expect(parseScriptSrc("", "https://fb").origin).toBe("https://fb");
    expect(parseScriptSrc("::not a url::", "https://fb").origin).toBe("https://fb");
});

test("GT-domsel: swipeVector 방향→벡터", () => {
    expect(swipeVector("left", 100)).toEqual({ dx: 100, dy: 0 });
    expect(swipeVector("right", 100)).toEqual({ dx: -100, dy: 0 });
    expect(swipeVector("up", 50)).toEqual({ dx: 0, dy: 50 });
    expect(swipeVector("down", 50)).toEqual({ dx: 0, dy: -50 });
});

// 최소 Element 흉내(genSelector가 쓰는 속성만).
function fake(tag: string, opts: { id?: string; cls?: string; parent?: any } = {}): any {
    return {
        nodeType: 1,
        tagName: tag.toUpperCase(),
        id: opts.id || "",
        getAttribute: (name: string) => (name === "class" ? (opts.cls || null) : null),
        parentElement: opts.parent || null,
    };
}

test("GT-domsel: id가 있으면 #id", () => {
    expect(genSelector(fake("a", { id: "main" }))).toBe("#main");
});

test("GT-domsel: 클래스 없으면 tag 경로 일반화(리스트 패턴 전체)", () => {
    // ul > li > a 구조, 클래스/ id 없음 → 위치한정(nth) 없이 'ul > li > a'
    const ul = fake("ul");
    const li = fake("li", { parent: ul });
    const a = fake("a", { parent: li });
    expect(genSelector(a)).toBe("ul > li > a");
});

test("GT-domsel: 조상에 클래스가 있으면 거기서 멈춰 그 클래스로 한정", () => {
    const wrap = fake("div", { cls: "rank-list" });
    const li = fake("li", { parent: wrap });
    const a = fake("a", { parent: li });
    expect(genSelector(a)).toBe("div.rank-list > li > a");
});

test("GT-domsel: nth-of-type 같은 위치 한정을 쓰지 않는다(과구체 방지)", () => {
    const ul = fake("ul");
    const li = fake("li", { parent: ul });
    const a = fake("a", { parent: li });
    const sel = genSelector(a);
    expect(sel.includes("nth-of-type")).toBe(false);
});

test("GT-domsel: 깊이 3에서 멈춘다(셀렉터 과도 길어짐 방지)", () => {
    let cur: any = null;
    for (const t of ["section", "div", "ul", "li", "a"]) {
        cur = fake(t, { parent: cur });
    }
    // a(li(ul(div(section))))에서 a부터 위로 3개만 → 'ul > li > a'
    const parts = genSelector(cur).split(" > ");
    expect(parts.length).toBeLessThanOrEqual(3);
});
