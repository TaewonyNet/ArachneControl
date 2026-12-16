/**
 * GT-uistep — 교정 타임라인의 ACTION_SCHEMA 단위테스트(bun test).
 *
 * 배포되는 그대로의 src/arachne/ui/schema.js(tsc 산출물, 스크립트 모드)를 평가해 검사한다.
 * 칸 정의가 서버 모델과 맞는지는 tsc(생성 타입 actions.gen.d.ts)가, 동작은 이 테스트가 본다.
 */
import { expect, test } from "bun:test";
import { readFileSync } from "fs";
import { join } from "path";

const code = readFileSync(join(import.meta.dir, "..", "schema.js"), "utf8");
const mod = new Function(code + "; return {ACTION_SCHEMA, defaultValuesFor, stepArgSummary};")() as {
    ACTION_SCHEMA: Record<string, {
        fields: Array<{ key: string; type: string; required?: boolean; default?: unknown }>;
        toPayload: (v: Record<string, unknown>) => Record<string, unknown>;
        fromPayload: (s: Record<string, unknown>) => Record<string, unknown>;
        summary: (s: Record<string, unknown>) => string;
        category: string;
    }>;
    defaultValuesFor: (action: string) => Record<string, unknown>;
    stepArgSummary: (s: Record<string, unknown>) => { text: string; warn: boolean };
};
const { ACTION_SCHEMA, defaultValuesFor, stepArgSummary } = mod;

test("GT-uistep: click/hover → selector", () => {
    expect(ACTION_SCHEMA.click.toPayload({ selector: ".btn" })).toEqual({ action: "click", selector: ".btn" });
    expect(ACTION_SCHEMA.hover.toPayload({ selector: "#menu" })).toEqual({ action: "hover", selector: "#menu" });
});

test("GT-uistep: extract → selector + fields, 빈 필드는 기본 text,href", () => {
    expect(ACTION_SCHEMA.extract.toPayload({ selector: "li a", fields: ["text", "href"] })).toEqual({
        action: "extract", selector: "li a", fields: ["text", "href"],
    });
    expect(ACTION_SCHEMA.extract.toPayload({ selector: "li a", fields: [] })).toEqual({
        action: "extract", selector: "li a", fields: ["text", "href"],
    });
});

test("GT-uistep: scroll → mode에 따라 to(bottom/selector) 또는 by(px)", () => {
    expect(ACTION_SCHEMA.scroll.toPayload({ mode: "bottom", value: "" })).toEqual({ action: "scroll", to: "bottom" });
    expect(ACTION_SCHEMA.scroll.toPayload({ mode: "selector", value: "#more" })).toEqual({ action: "scroll", to: "#more" });
    expect(ACTION_SCHEMA.scroll.toPayload({ mode: "px", value: "800" })).toEqual({ action: "scroll", by: 800 });
});

test("GT-uistep: scroll fromPayload은 toPayload의 역함수(왕복 일치)", () => {
    const cases = [{ action: "scroll", to: "bottom" }, { action: "scroll", to: "#more" }, { action: "scroll", by: 800 }];
    for (const c of cases) {
        expect(ACTION_SCHEMA.scroll.toPayload(ACTION_SCHEMA.scroll.fromPayload(c))).toEqual(c);
    }
});

test("GT-uistep: swipe → selector + direction(고정 left) + times", () => {
    expect(ACTION_SCHEMA.swipe.toPayload({ selector: "#rail", times: "3" })).toEqual({
        action: "swipe", selector: "#rail", direction: "left", times: 3,
    });
});

test("GT-uistep: wait → mode에 따라 until(selector) 또는 ms", () => {
    expect(ACTION_SCHEMA.wait.toPayload({ mode: "selector", value: "#loaded" })).toEqual({ action: "wait", until: "#loaded" });
    expect(ACTION_SCHEMA.wait.toPayload({ mode: "ms", value: "500" })).toEqual({ action: "wait", ms: 500 });
});

test("GT-uistep: type → selector + text + submit(기본 false)", () => {
    expect(ACTION_SCHEMA.type.toPayload({ selector: "textarea", text: "hi" })).toEqual({
        action: "type", selector: "textarea", text: "hi", submit: false,
    });
    expect(ACTION_SCHEMA.type.toPayload({ selector: "textarea", text: "hi", submit: true })).toEqual({
        action: "type", selector: "textarea", text: "hi", submit: true,
    });
});

test("GT-uistep: type fromPayload은 toPayload의 역함수(왕복 일치)", () => {
    const c = { action: "type", selector: "#q", text: "hello", submit: true };
    expect(ACTION_SCHEMA.type.toPayload(ACTION_SCHEMA.type.fromPayload(c))).toEqual(c);
});

test("GT-uistep: drag → from_sel/to_sel", () => {
    expect(ACTION_SCHEMA.drag.toPayload({ from_sel: ".a", to_sel: ".b" })).toEqual({
        action: "drag", from_sel: ".a", to_sel: ".b",
    });
});

test("GT-uistep: frame_extract → url/selector/fields/wait_ms(+기본값)", () => {
    expect(ACTION_SCHEMA.frame_extract.toPayload({ url: "https://x/1", selector: ".h", fields: ["text"], wait_ms: "" })).toEqual({
        action: "frame_extract", url: "https://x/1", selector: ".h", fields: ["text"], wait_ms: 6000,
    });
});

test("GT-uistep: frame_tour → urls 배열 + dwell_ms/wait_ms", () => {
    expect(ACTION_SCHEMA.frame_tour.toPayload({
        urls: ["https://x/1", "https://x/2"], selector: ".h", fields: ["text"], dwell_ms: "2000", wait_ms: "",
    })).toEqual({
        action: "frame_tour", urls: ["https://x/1", "https://x/2"], selector: ".h",
        fields: ["text"], dwell_ms: 2000, wait_ms: 6000,
    });
});

// UX: 액션별 필드 정의(스키마)가 표준화됐는지 — 이전엔 arg/arg2/arg3/arg4가 액션마다
// 다른 의미를 가져 사용자가 매번 폼을 재학습해야 했다(클릭 이동 입력 검토 항목).
test("GT-uistep: 스키마 필드 — extract는 selector+fields 2개, click/hover는 selector 1개", () => {
    expect(ACTION_SCHEMA.extract.fields.map((f) => f.key)).toEqual(["selector", "fields"]);
    expect(ACTION_SCHEMA.click.fields.map((f) => f.key)).toEqual(["selector"]);
    expect(ACTION_SCHEMA.hover.fields.map((f) => f.key)).toEqual(["selector"]);
});

test("GT-uistep: 스키마 필드 — scroll/wait는 enum(mode) + dynamic(value) 2필드로 '또는' 의미를 명시", () => {
    expect(ACTION_SCHEMA.scroll.fields.map((f) => f.type)).toEqual(["enum", "dynamic"]);
    expect(ACTION_SCHEMA.wait.fields.map((f) => f.type)).toEqual(["enum", "dynamic"]);
});

test("GT-uistep: defaultValuesFor — extract 기본값은 fields=[text,href]", () => {
    expect(defaultValuesFor("extract").fields).toEqual(["text", "href"]);
});

test("GT-uistep: defaultValuesFor — scroll 기본 모드는 bottom(값 입력칸 불필요)", () => {
    expect(defaultValuesFor("scroll").mode).toBe("bottom");
});

test("GT-uistep: defaultValuesFor — type 기본값은 text='', submit=false", () => {
    expect(defaultValuesFor("type")).toEqual({ selector: "", text: "", submit: false });
});

// UX: "미입력" 경고는 실제로 필요한 정적 필드가 빌 때만 — scroll(by px)처럼 모드 기반으로
// 완결되는 액션을 오탐(false positive)으로 경고하면 안 된다(리뷰에서 실측한 버그, 수정됨).
test("GT-uistep: stepArgSummary — extract에 selector 없으면 경고", () => {
    const r = stepArgSummary({ action: "extract", selector: "", fields: ["text"] });
    expect(r.warn).toBe(true);
});

test("GT-uistep: stepArgSummary — scroll by:800(정적 필드 없음)은 경고 아님, 값은 'by 800px'", () => {
    const r = stepArgSummary({ action: "scroll", by: 800 });
    expect(r.warn).toBe(false);
    expect(r.text).toBe("by 800px");
});

test("GT-uistep: stepArgSummary — click에 selector 있으면 그대로 표시, 경고 없음", () => {
    const r = stepArgSummary({ action: "click", selector: ".btn" });
    expect(r.warn).toBe(false);
    expect(r.text).toBe(".btn");
});

test("GT-uistep: stepArgSummary — type은 selector 없으면 경고", () => {
    const r = stepArgSummary({ action: "type", selector: "", text: "hi", submit: false });
    expect(r.warn).toBe(true);
});
