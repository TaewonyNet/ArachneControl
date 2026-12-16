/**
 * GT-action-dom — 로더의 DOM 액션을 실제 튜토리얼 상점(src/arachne/tutorial/shop.html)에서 검사한다.
 *
 * 브라우저 없이 happy-dom 창에 shop.html 을 그대로 올리고(인라인 스크립트 실행 = 더보기 동작 포함)
 * runCoreAction 을 부른다. 튜토리얼 2·3부가 기대하는 흐름(observe → click #more → wait → extract 10개)이
 * 여기서 먼저 깨지므로, e2e(헤드리스 크롬)까지 가지 않고 원인을 좁힐 수 있다.
 */
import { afterEach, expect, test } from "bun:test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { Window } from "happy-dom";
import { createActionRunner, isCoreAction, runCoreAction } from "./actions";
import type { ActionEnv, ActionSpec, Verify } from "./actions";

const SHOP_HTML = readFileSync(join(import.meta.dir, "..", "..", "tutorial", "shop.html"), "utf-8");
const ALL_NAMES = [
    "거미줄 노트 A5", "실크 젤펜 0.38", "육각 연필 12본", "투명 자 30cm", "마스킹테이프 세트",
    "크라프트 봉투 10매", "미니 스테이플러", "형광펜 5색", "포스트잇 대용량", "가죽 필통",
];

let windows: Window[] = [];
afterEach(async () => {
    for (const w of windows) { await w.happyDOM.close(); }
    windows = [];
});

/**
 * html 을 올린 창. 스크립트 실행은 저장소의 shop.html 에만 켠다 — 우리가 쓴 파일이고 외부 리소스가
 * 없어서(GT-tutorial) happy-dom 의 "신뢰 못 할 코드" 경고 대상이 아니다. 테스트 안 HTML 은 끈다.
 */
async function open(html: string, url = "http://localhost:8000/tutorial/shop.html"): Promise<ActionEnv> {
    const js = html === SHOP_HTML;
    const win = new Window({
        url,
        settings: { enableJavaScriptEvaluation: js, suppressInsecureJavaScriptEnvironmentWarning: js },
    });
    windows.push(win);
    win.document.write(html);
    await win.happyDOM.waitUntilComplete();
    const w = win as unknown as Window & typeof globalThis;
    return {
        doc: w.document as unknown as Document,
        win: w,
        sleep: (ms: number) => new Promise((r) => w.setTimeout(r, ms)),
    };
}

async function run(env: ActionEnv, spec: ActionSpec): Promise<Verify> {
    const p = runCoreAction(spec, env);
    expect(p).not.toBeNull();
    return await (p as Promise<Verify>);
}

function names(env: ActionEnv): string[] {
    return Array.from(env.doc.querySelectorAll("a.name")).map((e) => (e.textContent || "").trim());
}

test("GT-action-dom: 상점은 처음 5개만 보여 준다(튜토리얼 전제)", async () => {
    const env = await open(SHOP_HTML);
    expect(names(env)).toEqual(ALL_NAMES.slice(0, 5));
});

test("GT-action-dom: observe — 상품 목록(a.name 5)과 더보기 버튼(#more)을 셀렉터로 알려 준다", async () => {
    const env = await open(SHOP_HTML);
    const v = await run(env, { action: "observe" });
    expect(v.url).toBe("http://localhost:8000/tutorial/shop.html");
    expect(v.title).toContain("거미줄 문구점");
    const lists = v.lists as Array<{ selector: string; count: number; sample: string[] }>;
    const nameGroup = lists.find((g) => g.selector === "a.name");
    expect(nameGroup?.count).toBe(5);
    expect(nameGroup?.sample[0]).toBe("거미줄 노트 A5");
    const buttons = v.buttons as Array<{ selector: string; matches: number; text: string }>;
    expect(buttons).toContainEqual({ selector: "#more", matches: 1, text: "더보기 (5개 더)" });
});

test("GT-action-dom: observe 는 Arachne 자신의 UI(__arachne*)를 빼고 센다", async () => {
    const env = await open(
        '<body><div id="__arachne_ui"><button>닫기</button><i class="x">a</i><i class="x">b</i><i class="x">c</i></div>'
        + '<button id="go">가기</button></body>',
    );
    const v = await run(env, { action: "observe" });
    expect(v.buttons).toEqual([{ selector: "#go", matches: 1, text: "가기" }]);
    expect(v.lists).toEqual([]);
});

test("GT-action-dom: click #more → wait until 6번째 상품 → extract 로 10개 전부(튜토리얼 2부)", async () => {
    const env = await open(SHOP_HTML);
    const click = await run(env, { action: "click", selector: "#more" });
    expect(click.found).toBe(1);
    expect(click.dom_delta as number).toBeGreaterThan(0);  // 버튼 글자가 '불러오는 중…' 으로 바뀜

    const wait = await run(env, { action: "wait", until: ".product:nth-child(6)" });
    expect(wait).toEqual({ satisfied: true });

    const ex = await run(env, { action: "extract", selector: "a.name", fields: ["text", "href"] });
    expect(ex.count).toBe(10);
    expect(ex.items).toBe(20);
    const sample = ex.sample as Array<{ field: string; value: string | null }>;
    expect(sample.filter((i) => i.field === "text").map((i) => i.value)).toEqual(ALL_NAMES);
    expect(sample[1]).toEqual({ field: "href", value: "http://localhost:8000/tutorial/item/1" });
});

test("GT-action-dom: 없는 셀렉터 click 은 found 0, DOM 도 그대로", async () => {
    const env = await open(SHOP_HTML);
    const v = await run(env, { action: "click", selector: "#nope" });
    expect(v).toEqual({ found: 0, dom_delta: 0 });
    expect(names(env).length).toBe(5);
});

test("GT-action-dom: wait until 이 끝내 안 나타나면 satisfied false(약 4초 상한)", async () => {
    const env = await open("<body><p>x</p></body>");
    let slept = 0;
    env.sleep = (ms: number) => { slept += ms; return Promise.resolve(); };  // 가짜 시계
    const v = await run(env, { action: "wait", until: "#never" });
    expect(v).toEqual({ satisfied: false });
    expect(slept).toBe(4100);
});

test("GT-action-dom: wait ms 는 그 시간만큼 쉰다", async () => {
    const env = await open("<body></body>");
    const waits: number[] = [];
    env.sleep = (ms: number) => { waits.push(ms); return Promise.resolve(); };
    expect(await run(env, { action: "wait", ms: 750 })).toEqual({ satisfied: true });
    expect(waits).toEqual([750]);
});

test("GT-action-dom: type — input 값이 바뀌고 input 이벤트가 나간다, submit 이면 Enter", async () => {
    const env = await open('<body><input id="q" name="q"><p id="log"></p></body>');
    const q = env.doc.getElementById("q") as HTMLInputElement;
    const seen: string[] = [];
    q.addEventListener("input", () => seen.push("input:" + q.value));
    q.addEventListener("keydown", (e) => seen.push("key:" + (e as KeyboardEvent).key));

    const v = await run(env, { action: "type", selector: "#q", text: "필통", submit: true });
    expect(v).toEqual({ found: 1, submitted: true });
    expect(q.value).toBe("필통");
    expect(seen).toEqual(["input:필통", "key:Enter"]);
});

test("GT-action-dom: type — 입력칸이 아니면 found 0, submit 도 안 함", async () => {
    const env = await open('<body><div id="d">x</div></body>');
    expect(await run(env, { action: "type", selector: "#d", text: "a", submit: true }))
        .toEqual({ found: 0, submitted: false });
});

test("GT-action-dom: hover — mouseover 로 생긴 자식 수를 센다", async () => {
    const env = await open('<body><ul id="m"></ul></body>');
    const m = env.doc.getElementById("m") as HTMLElement;
    m.addEventListener("mouseover", () => { m.appendChild(env.doc.createElement("li")); });
    expect(await run(env, { action: "hover", selector: "#m" })).toEqual({ found: 1, child_delta: 1 });
});

test("GT-action-dom: 이 모듈이 맡는 액션만 처리하고 나머지는 null(로더 몫)", async () => {
    const env = await open("<body></body>");
    for (const a of ["drag", "swipe", "fetch_image", "frame_extract", "frame_tour", "read_clipboard"]) {
        expect(runCoreAction({ action: a, selector: "#x" }, env)).toBeNull();
    }
    expect(isCoreAction({ action: "click" })).toBe(false);  // 셀렉터 없는 click 은 무시(기존 동작)
    expect(isCoreAction({ action: "observe" })).toBe(true);
});

// 전체 재생은 click → wait 500 → extract 를 0.7초 간격으로 보내지만 로더 폴링은 2초라 한 번에 같이 온다.
const REPLAY: ActionSpec[] = [
    { action: "click", selector: "#more" },
    { action: "wait", ms: 500 },
    { action: "extract", selector: "a.name", fields: ["text", "href"] },
];

test("GT-action-dom: (재현) 한 폴링에 온 단계들을 동시에 돌리면 extract 가 더보기 전 5개만 본다", async () => {
    const env = await open(SHOP_HTML);
    const results = await Promise.all(REPLAY.map((s) => run(env, s)));
    expect(results[2].count).toBe(5);
});

test("GT-action-dom: 실행기는 받은 순서대로 하나씩 — extract 가 10개, 결과도 순서대로", async () => {
    const env = await open(SHOP_HTML);
    const got: Array<[string, Verify]> = [];
    const others: string[] = [];
    const runner = createActionRunner(env, (spec, v) => got.push([spec.action, v]), (spec) => others.push(spec.action));
    const done = REPLAY.map((s) => runner(s));          // 한 번에 받음
    runner({ action: "drag", from_sel: "#a", to_sel: "#b" });  // 이 모듈 밖의 액션은 넘긴다
    await done[2];
    expect(got.map(([a]) => a)).toEqual(["click", "wait", "extract"]);
    expect(got[2][1].count).toBe(10);
    await runner({ action: "wait", ms: 1 });
    expect(others).toEqual(["drag"]);
});

test("GT-action-dom: 실행기 — 결과 처리에서 예외가 나도 다음 액션은 돈다", async () => {
    const env = await open("<body><p>x</p></body>");
    const seen: string[] = [];
    const runner = createActionRunner(env, (spec) => {
        seen.push(spec.action);
        if (spec.action === "observe") { throw new Error("boom"); }
    }, () => {});
    runner({ action: "observe" });
    await runner({ action: "wait", ms: 1 });
    expect(seen).toEqual(["observe", "wait"]);
});

test("GT-action-dom: 실행기 — 결과 전송(onResult 의 Promise)이 끝나야 다음 액션을 시작한다", async () => {
    const env = await open("<body><p>x</p></body>");
    const log: string[] = [];
    const runner = createActionRunner(env, (spec) => {
        log.push("send:" + spec.action);
        return new Promise<void>((r) => setTimeout(() => { log.push("delivered:" + spec.action); r(); }, 30));
    }, () => {});
    runner({ action: "wait", ms: 1 });
    await runner({ action: "observe" });
    expect(log).toEqual(["send:wait", "delivered:wait", "send:observe", "delivered:observe"]);
});
