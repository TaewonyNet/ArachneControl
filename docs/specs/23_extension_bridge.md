# 23. Extension Bridge — 브라우저 확장 기반 통신 채널 (계획, 미구현)

**책임:** `D-csp-script-src`(`00_ARCHITECTURE.md`)가 남긴 잔여 문제 — 인라인 북마크릿도 로더
"실행"만 우회할 뿐 이후 폴링/커맨드 수신(`doPoll`/`loadCommandProgram`/`handleSync`, 전부
외부 origin `<script src>` JSONP)까지는 못 뚫는다 — 를 브라우저 확장 콘텐츠 스크립트로
해결하는 방법을 계획한다.

**해소:** 확장 콘텐츠 스크립트는 격리된 실행 컨텍스트(isolated world)에서 돌아 **페이지의 CSP를
전혀 적용받지 않는다**(Chrome/Firefox 공식 문서에 명시된 의도된 예외 — 취약점이 아니다).
`fetch()`/폴링을 콘텐츠 스크립트 자신의 컨텍스트에서 하면 `connect-src`·`script-src`·`img-src`
전부 무관해진다 — `D-csp-script-src`가 기록한 "4~5개 채널이 전부 잠기면 방법이 없다"는 결론은
**북마크릿(페이지 컨텍스트에 갇힘) 한정**이었고, 확장은 애초에 그 갇힘 자체가 없다.

> ⚠️ **이 문서는 계획서다 — 코드는 아직 없다.** "가이드라인만 제시" 요청에 따라 설계·트레이드오프·
> 구현 순서만 정리한다. 실제 `manifest.json`/콘텐츠 스크립트 작성은 별도 세션에서 이 문서를
> 기준으로 진행한다.

---

## 0. 배경 — 이번 세션 실측 근거 요약

- 북마크릿의 `javascript:` 실행 자체는 CSP 밖이지만, 그 안에서 만드는 `<script src=로더>`는
  대상 페이지 `script-src` 검사를 받는다(`D-csp-script-src`).
- 인라인 북마크릿(로더 전체를 본문에 직접 실행)으로 **최초 로더 기동**은 우회 성공(실측:
  `script-src 'self'` 로컬 픽스처에서 `window.__arachneV2Loaded===true` 확인).
- 그러나 로더의 `doPoll()`/`loadCommandProgram()`/`handleSync()`가 여전히 **별도의 외부 origin
  `<script src>` JSONP**라 똑같이 막힘(실측: 같은 픽스처에서 `connected` 계속 `False`,
  `tests/e2e/test_e2e_inline_bookmarklet_csp.py`).
- iframe으로 대상 사이트를 감싸는 방식은 검토 후 기각 — SOP(cross-origin `contentDocument` 차단)
  + `frame-ancestors`(대상이 임베딩 자체를 거부, 실측: twitter.com·chase.com 모두 명시적 차단)
  이중 장벽이라 지금 방식보다 후퇴.
- 실행 위치와 무관하게, **페이지 컨텍스트 안에서 실행되는 코드는 항상 그 페이지의 CSP를
  적용받는다** — 유일하게 이 굴레 밖에 있는 실행 컨텍스트가 브라우저 확장 콘텐츠 스크립트다.

## 1. 경계 선언 (Non-goals)

- **새 액션·새 권한을 만들지 않는다.** 확장은 오직 *통신 채널*을 바꾸는 것 — `click`/`type`/
  `extract`/`fetch_image`/... 액션 화이트리스트(`domain/actions.py`)와 행위 검증 로직은 그대로
  재사용한다. `script`/`eval` 노출 금지 원칙(`D-script-optin`)도 동일하게 유지.
- **자동 대량 배포·Chrome 웹스토어 게시가 목표가 아니다.** 1차는 "unpacked extension"(개발자
  모드 로컬 로드) 개인 사용 도구. 스토어 게시는 리뷰 정책(원격 코드 실행형 확장 제한 등) 별도 검토 필요.
- **봇 회피·대량 스크래핑은 여전히 비목표**(`specs/18` §0·`specs/22` §1과 동일 원칙). 통신 채널이
  넓어진다고 대상 사이트의 ToS·robots 판단 기준이 바뀌지 않는다 — 오히려 CSP를 이 정도로
  엄격히 건 사이트(github·twitter·paypal급)일수록 자동화 탐지·계정 정지 집행도 공격적이므로,
  실사용 전 그 사이트의 ToS를 반드시 별도 확인한다.
- **host_permissions 범위는 최소로 시작한다.** "모든 사이트"보다 "필요한 사이트만"이 기본값 — §3 참고.

## 2. 왜 확장은 D-csp-script-src의 잔여 문제를 완전히 푸는가

| 통신 채널 | 북마크릿(인라인 포함) | 확장 콘텐츠 스크립트 |
|---|---|---|
| 최초 로더 기동 | 인라인이면 우회(§`D-csp-script-src`) | 애초에 "로더 기동"이라는 단계가 없음 — 확장 설치 시점에 이미 존재 |
| 폴링(명령 수신) | `<script src>` JSONP → **script-src에 막힘** | 콘텐츠 스크립트의 `fetch()` → **CSP 미적용** |
| 결과 회신 | `<img src>` 비콘 → img-src 필요 | `fetch()` → **CSP 미적용**(비콘 트릭 자체가 불필요해짐) |
| DOM 조작(click/type/extract) | 페이지와 동일 컨텍스트에서 직접 | 콘텐츠 스크립트도 **같은 DOM을 공유**(격리되는 건 JS 실행 컨텍스트뿐, DOM은 공유) — 기존 `executeAction` 로직 그대로 재사용 가능 |

즉 확장 모드에서는 `uploadImageChunked`의 청크 분할·`<img>` 비콘, `doPoll`의 JSONP 같은
CSP 우회 트릭 자체가 **불필요해진다** — 콘텐츠 스크립트가 그냥 `fetch()`로 서버와 통신하면 된다.
이건 코드를 더 복잡하게 만드는 게 아니라 오히려 **단순화**하는 방향이다.

## 3. 권한 모델 — 두 가지 옵션(사용자 선택 대기 중, 미확정)

### 옵션 A — `<all_urls>` + 아이콘 클릭 시점 주입 (기본 권장)

```json
// manifest.json (Manifest V3)
{
  "manifest_version": 3,
  "name": "Arachne Bridge",
  "permissions": ["scripting", "activeTab"],
  "host_permissions": ["<all_urls>"],
  "action": {},
  "background": { "service_worker": "background.js" }
}
```
```js
// background.js
chrome.action.onClicked.addListener((tab) => {
  chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content_loader.js"] });
});
```
- `host_permissions`는 넓지만(설치 시 "모든 사이트 데이터 읽기/변경" 경고), **실제 주입은
  사용자가 확장 아이콘을 누른 탭에만** — 북마크릿과 사용 흐름이 거의 동일(클릭 트리거).
- `activeTab`만으로도 충분할 수 있어(아이콘 클릭 = user gesture) `host_permissions`를
  아예 뺄 수 있는지는 §5 구현 단계에서 확인 필요.

### 옵션 B — manifest `content_scripts` 매칭(사이트 지정, 자동 주입)

```json
{
  "content_scripts": [{
    "matches": ["https://grok.com/*"],
    "js": ["content_loader.js"],
    "run_at": "document_idle"
  }]
}
```
- 권한은 지정 사이트로 최소화되지만, **사이트를 추가할 때마다 manifest 수정 + 확장 리로드** 필요.
- 북마크릿 클릭조차 필요 없이 방문 시 자동 주입 — 옵션 A보다 자동화 수준이 한 단계 높다(그만큼
  "매번 명시적으로 트리거"라는 북마크릿의 안전장치가 없어짐 — §1 Non-goals의 ToS 주의 재확인).

**결정 보류**: 사용자가 "가이드라인만" 요청 — 실제 구현 시점에 옵션 A/B 중 선택(또는 A를 기본,
B는 특정 반복 대상 사이트에 한해 옵션으로 병행) 확정 필요.

## 4. 콘텐츠 스크립트가 재사용할 기존 로직

`loader.ts`에서 **CSP 우회 트릭과 무관한 부분**은 그대로 재사용(중복 구현 금지):

- `dom_utils.ts`: `genSelector`·`extractItems`(img_loaded 포함)·`parseScriptSrc`·`swipeVector` — 순수
  DOM 로직, 실행 컨텍스트와 무관하게 동일하게 동작.
- `dom_utils.ts`의 `summarizePage`(`observe`), `actions.ts`의 `runCoreAction`(click·scroll·hover·wait·type·extract·observe)·
  `createActionRunner`(순차 실행기) — 이미 `loader.ts`에서 떼어 낸 순수 모듈.
- `executeAction`의 나머지 action 분기(`drag`/`swipe`/`read_clipboard`/`fetch_image`/`frame_extract`/`frame_tour`) —
  DOM 조작 자체는 컨텍스트 무관.

**교체가 필요한 부분(통신 계층만)**:

- `doPoll()`(JSONP) → `fetch(SERVER_ORIGIN + '/agent/poll.js?op=...')` 또는 더 적합한 JSON
  엔드포인트 신설(JSONP `cb=` 콜백 파라미터가 불필요해지므로 `/agent/poll.js`를 그대로 쓰기보다
  순수 JSON 반환 엔드포인트를 새로 파는 게 깔끔 — §5 구현 단계에서 결정).
- `sendActionResult`/`sendCollection`/`sendTrial`(`<img>` 비콘) → `fetch()` POST로 직접.
- `uploadImageChunked`(청크 분할) → 확장 모드에서는 **불필요** — `fetch()`로 원본 바이트를
  한 번에 업로드(기존 `POST /agent/blob` 경로 그대로, `fetch_image` 액션의 이미지 다운로드도
  이미 `fetch()`라 변경 없음 — 업로드 쪽만 청크 분할을 건너뛰면 됨).
- `resolveScriptMeta()`의 `window.__ARACHNE_INLINE__` 분기 → 확장 모드에서는 `chrome.storage`
  또는 `chrome.scripting.executeScript`의 `args`로 `{origin, op}`를 주입하는 방식으로 대체.

## 5. 구현 프로세스(단계별 계획 — 실제 착수 시 순서)

1. **통신 계층 추출**: `loader.ts`에서 "JSONP/비콘 트릭"과 "액션 실행/DOM 로직"을 분리 —
   지금은 한 파일에 섞여 있어 확장용 변형을 만들 때 중복이 생긴다. `transport` 인터페이스
   (`poll()`/`sendResult()`/`uploadBlob()`)를 두고 북마크릿용(JSONP+비콘)·확장용(fetch) 두
   구현체로 분리하는 게 유지보수상 깔끔(단, 지금 당장 리팩터링하진 않음 — 실제 확장 작업
   착수 시점에 같이 진행).
2. **최소 manifest + background + content script 골격** — 옵션 A(§3) 먼저 구현, 빈 페이지에서
   `connected: true`만 확인하는 스모크 테스트.
3. **fetch 기반 폴링 루프 이식** — `doPoll` 대체, `POLL_FAST`/`POLL_SLOW` 하트비트 로직은 그대로.
4. **액션 실행 로직 재사용 확인** — `dom_utils.ts`/`executeAction` 그대로 import해 동작 검증
   (별도 e2e: 실 CSP 엄격 사이트 대신 로컬 `strict_csp_site.py` 픽스처로 우선 검증 — 이번
   세션에서 확립한 패턴 그대로).
5. **패키징·설치 문서** — `chrome://extensions` 개발자 모드 "압축해제된 확장 프로그램 로드"
   안내를 `docs/95_MANUAL.md`에 추가.
6. **보안 리뷰** — `scripts/verify.py`에 확장 관련 게이트 추가 검토(예: content script가
   `eval`/`new Function` 안 쓰는지 정적 검사 — 기존 "MCP script 미노출" 게이트와 같은 패턴).

## 6. 이 문서가 구현으로 넘어가면

`00_ARCHITECTURE.md`의 결정 테이블에 `D-extension-bridge` 항목을 추가하고, 이 문서 서두의
"계획, 미구현" 태그를 제거한다. 구현 완료 후 이 스펙 문서 자체도 §5 진행 상황에 맞춰 갱신한다.
