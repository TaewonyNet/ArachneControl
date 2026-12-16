/**
 * GT-uistep — 인라인 핸들러(onclick="makeOp()" 등)가 부르는 이름이 실제 전역 함수인가.
 *
 * tsc 는 HTML 속성 안의 코드와 app.ts 가 문자열로 만드는 핸들러를 보지 못한다. 이름이 틀리면 버튼이 조용히
 * 고장 나므로, index.html·app.ts 의 on*="..." 에서 부르는 이름을 모아 배포 스크립트의 최상위 함수와 맞춘다.
 */
import { expect, test } from "bun:test";
import { readFileSync } from "fs";
import { join } from "path";

const UI = join(import.meta.dir, "..");
const html = readFileSync(join(UI, "index.html"), "utf8");
const appSrc = readFileSync(join(import.meta.dir, "app.ts"), "utf8");
const shipped = readFileSync(join(UI, "schema.js"), "utf8") + readFileSync(join(UI, "app.js"), "utf8");

// 브라우저가 이미 가진 이름(핸들러 안에서 쓰는 내장).
const BUILTINS = new Set(["document", "event", "this", "window", "if", "return", "encodeURIComponent", "String"]);

function calledNames(source: string): Set<string> {
    const names = new Set<string>();
    for (const m of source.matchAll(/\bon[a-z]+=\\?["']([^"']*)/g)) {
        for (const c of m[1].matchAll(/(?<![.\w$])([A-Za-z_$][\w$]*)\s*\(/g)) { names.add(c[1]); }
    }
    return names;
}

function definedGlobals(js: string): Set<string> {
    const out = new Set<string>();
    for (const m of js.matchAll(/^(?:async\s+)?function\s+([\w$]+)|^(?:const|let|var)\s+([\w$]+)/gm)) {
        out.add(m[1] || m[2]);
    }
    return out;
}

test("GT-uistep: HTML·app.ts 의 인라인 핸들러가 부르는 이름은 모두 배포 스크립트의 전역 함수", () => {
    const defined = definedGlobals(shipped);
    const called = new Set([...calledNames(html), ...calledNames(appSrc)]);
    expect(called.size).toBeGreaterThan(20);  // 수집이 실제로 되는지(정규식이 비면 거짓 통과)
    const missing = [...called].filter((n) => !BUILTINS.has(n) && !defined.has(n));
    expect(missing).toEqual([]);
});
