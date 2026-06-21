/**
 * GT-uistep — 교정 타임라인의 buildStep 단위테스트(bun test).
 *
 * admin.py 인라인 UI의 실제 buildStep을 추출해 검증(중복·드리프트 없음).
 * 7개 액션 타입을 폼 입력(action,arg,arg2) → 타입 액션 객체로 빌드하는 복합 로직.
 */
import { expect, test } from "bun:test";
import { readFileSync } from "fs";

const src = readFileSync("src/arachne/api/v1/admin.py", "utf8");
function extractFn(name: string): string {
    const re = new RegExp("function " + name + "\\([^)]*\\)\\{[\\s\\S]*?\\n\\}");
    const mm = src.match(re);
    if (!mm) { throw new Error("admin.py에서 " + name + " 추출 실패"); }
    return mm[0];
}
// 추출한 함수 소스를 평가해 실제 UI 함수를 얻는다(중복·드리프트 없음).
const buildStep = new Function(extractFn("buildStep") + "; return buildStep;")() as (
    a: string, b: string, c: string,
) => Record<string, unknown>;
const stepFormSpec = new Function(extractFn("stepFormSpec") + "; return stepFormSpec;")() as (
    a: string,
) => { l1: string; p1: string; show2: boolean; l2?: string; p2?: string };

test("GT-uistep: click/hover → selector", () => {
    expect(buildStep("click", ".btn", "")).toEqual({ action: "click", selector: ".btn" });
    expect(buildStep("hover", "#menu", "")).toEqual({ action: "hover", selector: "#menu" });
});

test("GT-uistep: extract → selector + fields 분리", () => {
    expect(buildStep("extract", "li a", "text, href")).toEqual({
        action: "extract", selector: "li a", fields: ["text", "href"],
    });
    // fields 비면 기본 text,href
    expect(buildStep("extract", "li a", "")).toEqual({
        action: "extract", selector: "li a", fields: ["text", "href"],
    });
});

test("GT-uistep: scroll → to(있으면) 또는 by(px)", () => {
    expect(buildStep("scroll", "bottom", "")).toEqual({ action: "scroll", to: "bottom" });
    expect(buildStep("scroll", "", "800")).toEqual({ action: "scroll", by: 800 });
});

test("GT-uistep: swipe → selector + direction + times", () => {
    expect(buildStep("swipe", "#rail", "3")).toEqual({
        action: "swipe", selector: "#rail", direction: "left", times: 3,
    });
});

test("GT-uistep: wait → until(있으면) 또는 ms", () => {
    expect(buildStep("wait", "#loaded", "")).toEqual({ action: "wait", until: "#loaded" });
    expect(buildStep("wait", "", "500")).toEqual({ action: "wait", ms: 500 });
});

test("GT-uistep: drag → from_sel/to_sel", () => {
    expect(buildStep("drag", ".a", ".b")).toEqual({ action: "drag", from_sel: ".a", to_sel: ".b" });
});

// UX: 동작별 폼 설정 — 입력칸 의미가 액션마다 달라지는 동적 폼 로직.
test("GT-uistep: stepFormSpec — extract는 둘째칸(필드) 표시", () => {
    const s = stepFormSpec("extract");
    expect(s.show2).toBe(true);
    expect(s.l1).toContain("목록");
    expect(s.l2).toContain("필드");
});

test("GT-uistep: stepFormSpec — click/hover는 둘째칸 숨김", () => {
    expect(stepFormSpec("click").show2).toBe(false);
    expect(stepFormSpec("hover").show2).toBe(false);
});

test("GT-uistep: stepFormSpec — scroll/swipe/wait/drag 둘째칸 의미가 각각 다름", () => {
    expect(stepFormSpec("scroll").l2).toContain("픽셀");
    expect(stepFormSpec("swipe").l2).toBe("횟수");
    expect(stepFormSpec("wait").l2).toContain("ms");
    expect(stepFormSpec("drag").l2).toContain("끝");
});
