# 22. Frame Extract — 같은 출처 iframe 내비게이션-프리 추출 (Phase 7 후보)

**책임:** 목록 페이지에서 상세 페이지로 **풀 내비게이션 없이** 이동해 추출하는 액션(`frame_extract`)을
`specs/17`의 타입 액션 어휘에 추가한다. 목록 페이지(북마크릿이 붙은 최상위 문서)는 그대로 유지한 채,
같은 출처(same-origin) 상세 URL을 **숨김 iframe**으로 로드해 그 안에서 추출하고, iframe만 제거한다.

**해소:** 목록→상세 이동형 사이트(뉴스 목록→기사 상세 등)에서 `click` 액션으로 실제 최상위
내비게이션이 발생하면 **로더 스크립트가 함께 언로드되어 교정 세션이 끊기는 문제**(`connected: false`
전이)와, **앵커 클릭이 광고 스크립트에 가로채여 팝업/리다이렉트로 새는 문제**를 동시에 해결한다.

---

## 0. 배경 — 실측 근거 (HANDOFF 요약)

같은 도메인 목록→상세 흐름(예: 뉴스 목록 → 기사 상세 — `m.news.nate.com/section` → `/view/{id}`,
Google News 목록 → 기사)에서:

1. **`click` 액션으로 실제 이동 시** — 서버 로그: `found: N, dom_delta: …` 응답은 왔으나 직후
   `GET /agent/session` 폴링 결과 `"connected": false`로 전이. 최상위 문서가 언로드되며 로더가
   같이 사라져 세션이 끊김(사용자 실측 확인: "이동 함... 북마크릿이 풀려버리네").
2. **앵커 클릭은 사이트의 광고 오버레이에 가로채질 수 있음**(사용자 관찰: "광고창이 뜨는 페이지").
   `.click()`으로 진짜 링크를 트리거하면 광고 스크립트가 개입할 여지가 생긴다.
3. **같은 출처 iframe으로 우회 시 두 문제 모두 회피 검증됨** — `m.news.nate.com`에서 실측:
   - 목록 페이지 최상위 URL은 이동 없이 그대로 유지(`window.location.href` 불변).
   - 숨김 `<iframe>`에 상세 URL을 `src`로 직접 대입(앵커 `.click()` 미사용 → 광고 가로채기 경로 자체가 없음).
   - `iframe.contentDocument`를 **동일 출처이므로 CORS 없이 직접 read** — 상세 기사를 순차 로드해
     `h1` 텍스트 추출, `POST /api/v1/collect.json` → 서버 `status: stored` 확인.
   - **`frame_tour`(§8) 실측**: 북마크릿 1회로 실 네이트 최신뉴스 상위 10개를 전면 iframe으로
     순차 순회하며 본문 획득(10/10 · 순회 후 `connected: true`) — 수동 흐름의 **끊김 없는 자동 순회** 승격.

이 스펙은 위 실측을 코드화하는 것이 전부다. 새 개념을 발명하지 않는다.

> **적용 범위(법적·윤리):** 뉴스 목록→기사 등 **정당한 대상**만. `specs/08`(robots·ToS·rate-limit)과
> `specs/18 §0`(봇 회피·대량 스크래핑 비목표)을 동일하게 따른다. 저작권/불법 콘텐츠 대상 사용은 범위 밖.

## 1. 경계 선언 (Non-goals)

- **크로스 출처 iframe은 지원하지 않는다.** X-Frame-Options/CSP `frame-ancestors`로 대부분 차단되며,
  설령 로드되더라도 `contentDocument` 접근이 브라우저 SOP(Same-Origin Policy)에 의해 거부된다.
  → `frame_extract`는 **호출 시점에 `new URL(url).origin === location.origin` 검증을 강제**하고,
  불일치 시 클라이언트에서 즉시 거부(서버 왕복 없이 `{ok:false, error:"cross-origin"}`).
- **광고/트래킹 우회를 목적으로 만들지 않는다**(`specs/18` §0과 동일한 원칙). 부수 효과로 광고 클릭
  가로채기를 피하게 되는 것이지, 이 액션의 설계 목표가 아니다.
- iframe은 **1회성**(로드 → 추출 → 즉시 `removeChild`). 페이지에 상주시키지 않는다.

## 2. 타입 액션 추가 (`specs/17` §2 확장)

`src/arachne/domain/actions.py`에 추가:

```python
class FrameExtractAction(BaseModel):
    """같은 출처 상세 URL을 숨김 iframe으로 로드 후 추출(terminal). 최상위 문서는 이동하지 않는다."""

    action: Literal["frame_extract"]
    url: str                      # 절대 URL. window.location.origin과 다르면 클라에서 거부.
    selector: str
    fields: list[str]
    wait_ms: int = 6000            # iframe load 타임아웃(ms)


Action = Annotated[
    Union[
        ClickAction, DragAction, ScrollAction, HoverAction,
        WaitAction, SwipeAction, ExtractAction,
        FrameExtractAction,        # 추가
    ],
    Field(discriminator="action"),
]

ALLOWED_ACTIONS = frozenset({
    "click", "drag", "scroll", "hover", "wait", "swipe", "extract",
    "frame_extract",               # 추가
})
```
> 위 스니펫은 `frame_extract` 도입 시점의 스냅샷(당시 목록)이다 — 이후 `frame_tour`·`type`·
> `read_clipboard`·`fetch_image`·`observe`가 추가돼 현재 `ALLOWED_ACTIONS`는 13종이다. 최신 전체 목록은
> `specs/17` §2(액션 표) 또는 `domain/actions.py`를 참조.

- `parse_action`은 변경 없음(discriminated union이 자동으로 새 분기를 검증).
- `url`은 절대 URL 문자열만 허용(상대경로 금지 — 클라이언트가 `new URL(url, location.href)`로
  정규화하되, 정규화 후 origin 비교는 반드시 수행).

## 3. 클라이언트 실행기 (`src/arachne/client/ts/loader.ts` — `executeAction` 확장)

```ts
} else if (a === "frame_extract" && spec.selector && spec.url) {
  executeFrameExtract(spec);
}
```

```ts
function executeFrameExtract(spec) {
  var targetUrl;
  try {
    targetUrl = new URL(spec.url, window.location.href);
  } catch (e) {
    sendActionResult("frame_extract", { ok: false, error: "invalid_url" });
    return;
  }
  if (targetUrl.origin !== window.location.origin) {
    sendActionResult("frame_extract", { ok: false, error: "cross_origin_blocked", origin: targetUrl.origin });
    return;
  }
  var ifr = document.createElement("iframe");
  ifr.style.cssText = "position:fixed;top:-9999px;left:-9999px;width:800px;height:600px;";
  var done = false;
  function finish(result) {
    if (done) return;
    done = true;
    if (ifr.parentNode) ifr.parentNode.removeChild(ifr);
    sendActionResult("frame_extract", result);
  }
  ifr.onload = function () {
    try {
      var doc = ifr.contentDocument;
      var herr = frameHttpError(ifr.contentWindow);   // 4xx/5xx 면 "http_<코드>"
      if (herr) { finish({ ok: false, url: targetUrl.href, error: herr }); return; }
      var items = extractItems(spec.selector, spec.fields, doc);   // 기존 dom_utils.ts 재사용
      finish({ ok: true, url: targetUrl.href, count: items.length, items: items.slice(0, 40) });
    } catch (e) {
      finish({ ok: false, url: targetUrl.href, error: String(e) });
    }
  };
  document.body.appendChild(ifr);
  ifr.src = targetUrl.href;
  setTimeout(function () {
    finish({ ok: false, url: targetUrl.href, error: "timeout" });
  }, spec.wait_ms || 6000);
}
```

- `extractItems`는 `dom_utils.ts`에 이미 존재(`specs/17` 구현) — **재사용**, 신규 추출 로직 불필요.
- `sendActionResult`도 기존 함수 재사용(`specs/17` §3과 동일한 `verify` 회신 규약).
- **HTTP 오류 판정:** iframe 문서의 Navigation Timing `responseStatus`가 400 이상이면 `ok:false, error:"http_<코드>"`
  (`frameHttpError`) — 없는 상세 페이지를 "성공 0건"으로 알리지 않는다. `responseStatus`를 지원하지 않는 브라우저는 판정 생략.
- **결과는 `collections`에 저장되지 않는다** — `frame_extract`/`frame_tour`는 `action-result`로만 회신한다
  (세션의 최신 결과). 서버가 데이터 탭에 저장하는 건 `extract` 회신뿐이다(`specs/17 §4`, `calibrate.py:_save_extract`).
  레시피에 넣어 재생할 수는 있지만, 그 결과를 수집 데이터로 남기는 파이프는 아직 없다.

## 4. 행위 검증 (`specs/17` §3 확장)

| action | 검증 신호 |
|---|---|
| `frame_extract` | `ok`(성공 여부) · `count`(추출 값 수) · `items`(상위 40건) · `error`(`cross_origin_blocked`\|`invalid_url`\|`timeout`\|`http_<코드>`\|기타) |
| `frame_tour` | `ok`(**한 페이지라도 추출에 성공했을 때만** true) · `total` · `done` · `results[]`(최대 40, 각 `{url, ok, count, items(상위 8)}` 또는 `{url, ok:false, error}`) |

## 5. UI (`교정` 탭 — `specs/17` §6 확장)

- 액션 타임라인의 "동작" 드롭다운에 **`🪟 iframe 추출 (frame_extract)`** 항목 추가.
- 입력 필드: `url`(대상 상세 URL — 목록 페이지에서 클릭-픽으로 앵커 선택 시 그 `href`를 자동 채움),
  `셀렉터`, `필드(쉼표)`, `대기(ms)`.
- **샘플링 실행**: "이 셀렉터로 목록 링크 N개 순회" 버튼(선택) — 목록 페이지의 링크 목록을 먼저
  `extract`로 뽑은 뒤, 그 `href` 배열에 대해 `frame_extract`를 순차 발행(각 호출 사이
  `MCP_ACTION_MIN_INTERVAL_S`와 동일한 최소 간격 적용 — 서버 부하/탐지 방지 원칙 재사용).

## 6. 보안 (`specs/17` §0, `specs/18` §0과 동일선상)

- **same-origin 강제는 클라이언트뿐 아니라 서버 검증도 추가**: `frame_extract`의 `url`(`frame_tour`는 `urls` 각각)이
  이 op의 최근 `client_meta.url` origin과 다르면 거부(방어 심층화 — 클라 검증 우회 시나리오 대비). 판정은
  `domain/actions.py:frame_origin_violation` 하나 — HTTP `POST /agent/action`·`POST /agent/replay`(422)와
  MCP `action`·`run_recipe`(`MCPPolicyError`)가 공유. 최근 url을 모르면(수집 이력 없음) 통과 — 클라 검증에 맡긴다.
- `script`/`eval`과 달리 `frame_extract`는 **화이트리스트 셀렉터/필드 추출만 수행**하므로
  `specs/17` §0의 "script 금지" 경계를 벗어나지 않는다(임의 코드 실행 없음).
- MCP 표면(`specs/18`): `ALLOWED_ACTIONS`에 포함되므로 MCP `action`/`run_recipe`로도 그대로 도달한다(별도 필터 없음).
  서버측 origin 검사는 위와 같은 함수로 MCP 경로에도 적용된다. `check_mcp_no_script` 게이트는 `eval`류 토큰만 본다.

## 7. Golden Test

- **GT-frame-same-origin**: same-origin URL → iframe 로드 → `extractItems` 결과 회신(`ok:true`, `count>0`).
- **GT-frame-cross-origin-block**: cross-origin URL → 클라 즉시 거부(`ok:false, error:"cross_origin_blocked"`) **+ 서버측도 별도 cross-origin url 투입 시 422**(심층 방어 이중 검증).
- **GT-frame-timeout**: 로드되지 않는 URL(또는 mock 지연) → `wait_ms` 경과 후 `ok:false, error:"timeout"`.
- **GT-frame-session-alive**: `frame_extract` 실행 전후로 `GET /agent/session`의 `connected`가
  **`true`로 유지**됨을 단언(이 스펙의 존재 이유 — 세션 비단절이 핵심 계약).
- **GT-frame-recipe**(`tests/integration/test_frame_extract.py`): `frame_extract`를 포함한 레시피 저장 → 재로딩 시 단계 무결 보존.
  (재생 후 `collect` 도달은 검증하지 않는다 — 위 §3대로 frame 결과는 수집 데이터로 저장되지 않음.)

## 8. `frame_tour` — 전면(전체화면) iframe 다중페이지 순회 (v1.1.0)

§5의 "샘플링 순회"를 **가시적 UX**로 실현한 terminal 액션. `frame_extract`(단일·숨김)와 달리
**전면 iframe 하나**로 여러 상세를 차례로 이동하며 각각 추출한다.

```python
class FrameTourAction(BaseModel):
    action: Literal["frame_tour"]
    urls: list[str]            # 순회할 같은 출처 상세 URL들(각각 origin 검증)
    selector: str
    fields: list[str]
    dwell_ms: int = 1500       # 각 상세를 보여주는 시간(전면 iframe)
    wait_ms: int = 6000        # 각 iframe load 타임아웃
```

- **클라(`executeFrameTour`)**: `position:fixed; width:100vw; height:100vh; z-index:2147483647`
  전면 iframe 하나를 만들고, `urls`를 순차로 `ifr.src`에 대입(최상위 문서 불변) → 로드 대기
  (about:blank 초기 onload 무시) → `extractItems(selector, fields, doc)` → `dwell_ms` 표시 →
  다음. 전부 끝나면 iframe 제거 후 `sendActionResult("frame_tour", {ok, total, done, results[]})`.
  각 상세도 `http_<코드>` 판정(§3). 전체 `ok`는 한 항목이라도 `ok:true`일 때만.
  각 url은 `frame_extract`와 동일한 same-origin 검증(불일치는 그 항목만 `cross_origin_blocked`).
- **서버(`POST /agent/action`)**: `urls` **각각**을 op의 최근 client_meta.url origin과 대조(§6 동일).
- **결과**: `results[i] = {url, ok, count, items}` — 상세별 추출. 세션 비단절은 `frame_extract`와 동일.
- **검증(live)**: 실 m.news.nate.com 최신뉴스 상위 10개를 북마크릿 1회로 전면 순회하며 본문 획득
  (10/10 · 순회 후 `connected:true`), `tests/e2e/test_live_nate_bookmarklet.py`.

## Negative

- ❌ cross-origin iframe 허용(클라·서버 양쪽 미검증 통과) ❌ iframe을 추출 후에도 DOM에 잔존시킴
- ❌ `frame_extract`/`frame_tour` 결과를 `script`처럼 임의 코드 실행 경로로 확장 ❌ 순회에 최소 간격 미적용
  (레이트리밋 없는 대량 순회 — `specs/18` §0 "대규모 스크래핑 비목표" 위반)
