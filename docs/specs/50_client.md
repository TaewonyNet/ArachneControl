# 50. Client — 북마크릿·실행기·타겟 등록

**책임:** 타겟 페이지에 주입되어 서버 명령을 받아 실행하고 결과를 무손실 전송한다.
**모듈:** v1 로더 = `api/v1/identity.py:_build_loader_js`(서버 템플릿, `GET /agent/loader.js`) · v2 로더 = `src/arachne/client/ts/{loader,actions,dom_utils}.ts` → `scripts/build_client.sh`(bun) → `client/loader.v2.js`(ESM, `<script src>`용)·`client/loader.v2.iife.js`(인라인 북마크릿용) 체크인 · 북마크릿 문자열 = `identity.py:_build_bookmarklet[_inline]` · 타겟 등록(`settings.TARGETS` + 런타임 `POST /agent/targets`)

> ⚠️ **v1(현 구현, 아래) = `payload.script` eval.** **v2 목표 = 커맨드 인터프리터(`specs/16`)** — 클라는 TS 인터프리터(ES2017), 서버가 타입 커맨드로 통일 제어. 북마크릿은 기본적으로 v1·v2 동일(순수 로더, `<script src>`만) — 단 v2엔 `D-csp-script-src`
대응용 두 번째 형태(인라인, 로더 전체를 본문에 직접 임베딩 — 더 이상 "순수"가 아님)가
추가됐다(`docs/00_ARCHITECTURE.md` `D-csp-script-src`, `specs/15` §4).

---

## 타겟 등록 Contract (`settings.TARGETS`)
JSON(환경변수 `TARGETS` 또는 `.env`). 1차 무UI — 정적 등록:
```json
{ "example.com": { "version": 3, "script": "return {title: document.title}", "actions": [{"type":"scroll","args":{"to":"bottom"}}] } }
```
- 실타겟 예시(m.news.nate.com 최신뉴스)는 `tests/e2e`의 라이브 테스트(`-m live`) 참조.

## 북마크릿 (로더, 로직 0 — op 토큰만 박힘)
```js
javascript:(function(){var s=document.createElement('script');
 s.src='https://<server>/agent/loader.v2.js?op=op_a1b2c3...';document.body.appendChild(s);
 setTimeout(function(){ /* __arachneV2Loaded 가 안 서면 alert — CSP 우회형 안내 */ },4000);})();
```
- 현재 발급되는 북마크릿은 **v2**(`loader.v2.js`)를 로드한다. v1 `GET /agent/loader.js?op=`는 서버에 남아 있다(아래 v1 흐름).
- 설치본별로 **op 토큰이 박힌** 북마크릿(서버 발급, `specs/15` §1). 어느 도메인서 실행해도 같은 op → 도메인 넘는 통합.
- **v1 loader.js 동작**(`specs/15` §4): client_id 확보(localStorage 랜덤·GA식, 지문 미사용) → `POST /agent/register`(op+client) → `GET /agent/payload` → actions/script → collect. **모든 collect 봉투에 op_id·client_id·task_id 동봉**(매개).

## v1 실행기 — 무손실 + 2단계 (`_build_loader_js` 템플릿 안)
```js
// register → GET /agent/payload?target=<hostname> → task
// 1) actions 순차 수행 → sendData('action', {actions: actionResults})
// 2) 그다음 script 실행 → sendData('script', result | {error})
var fn = new Function('return (async () => { ' + (task.script || '') + ' })()');
```
- `sendData` = `fetch PUT <collect_endpoint>`, 실패 시 `new Image().src=/api/v1/collect.json?envelope=` 폴백.
- (v2의 `window._aaq` 큐·버퍼 드레인은 `specs/16 §4` — v1은 `_aaq`를 쓰지 않는다.)
- **실행 순서 불변:** action → collect → script → collect (`00_ARCHITECTURE §4.3`).
- **v1 액션:** `type:"scroll"`(문서 끝까지)·`type:"click"`(selector)만 실제 동작. 그 밖의 type은 아무것도 안 하고 `status:'ok'`로 기록된다. `wait`·`swipe` 등 풍부한 액션은 v2 교정 액션(`specs/17 §2`)으로 대체됐다.

## CSP 무력화 전송
- v1 명령 수신: 로더는 `fetch GET /agent/payload`를 쓴다. `GET /agent/payload.js`(`_aaq.push({...TaskPayload})`)는 서버에 있지만 v1 로더가 호출하지 않는다.
- v1 결과 전송: `fetch PUT /api/v1/collect`; 실패 시 폴백 `new Image().src="/api/v1/collect.json?envelope=<urlenc>"`.
- v2: 명령은 `<script src>` JSONP(`/agent/commands.js`, `/agent/poll.js`), 결과는 `<img src>` GET 비콘(`/api/v1/collect.json`·`/api/v1/action-result.json`·`/api/v1/trial.json`·`/api/v1/blob-chunk.json`) — `connect-src`/CORS 무관.
- 한계(이슈): GET 비콘 URL 길이 → 대용량은 청크/압축(검증 어려우면 BLOCKER 기록 후 진행).

## v2 인터프리터 보안 가드 (★ 전수 리뷰 반영 — 상세 `specs/16 §8`)
v2 `loader.v2.js`(`ts/loader.ts` 단일 소스)는 신뢰 경계(컨트롤 서버 응답)를 하드닝한다.
- **`script` opt-in(D-script-optin):** `new Function` eval은 기본 차단, 로더 `src ?allowScript=1`에서만.
- **`beacon` 오리진 제한(D-beacon-origin):** 송출 대상은 `SERVER_ORIGIN`만(임의 exfil 차단).
- **난수 crypto(D-client-crypto):** client_id·task_id·JSONP 콜백명 `crypto.getRandomValues` 우선.
- **중복 주입 가드:** 자가 `commands.js` 로드·폴링 부작용은 1회만(`__arachneV2Loaded`).
- **`op` 보간 새니타이즈(D-op-sanitize):** v1 `/agent/loader.js?op=`는 서버가 `op`를 화이트리스트
  정규화 후 본문 삽입(`specs/15`) — 반사형 인젝션 차단.
- **순차 액션 실행:** 폴링 한 번에 여러 액션이 와도 `actions.ts:createActionRunner`가 받은 순서대로 하나씩, 앞 액션의 결과 비콘 전송이 끝난 뒤 다음을 실행한다(한 액션 실패가 뒤를 막지 않음). click·scroll·hover·wait·type·extract·observe는 `actions.ts:runCoreAction`, 나머지(drag·swipe·read_clipboard·fetch_image·frame_*)는 `loader.ts:executeAction`.
- **extract 상한:** `sample`은 최대 `EXTRACT_MAX_VALUES`=200값(GET 비콘 주소 길이 ~65KB 안). `items`(전체 값 수)와 비교해 잘림을 알 수 있다.
- **iframe 페이지 제어(D-frame, v1.1.0):** `frame_extract`/`frame_tour`는 **같은 출처** 상세만 iframe
  로드(cross-origin 클라 즉시 거부 + 서버 422). `extractItems`를 iframe `contentDocument` root로 재사용. iframe 문서가 4xx/5xx면 `http_<코드>` 오류, `frame_tour` 전체 `ok`는 한 페이지라도 성공했을 때만.
  최상위 문서 불변 → 로더/세션 비단절 (`specs/22`).

## install.html (무UI 원칙)
- **최소 정적**(`GET /agent/install.html`): 안내 문구 한 줄. 실제 북마크릿 발급·드래그는 WebUI(`/ui`) 북마크릿 탭. ❌ 디자인 시스템·프리미엄 UI 금지(골드플레이팅).

## Negative (하지 말 것)
- ❌ 북마크릿에 수집 로직 하드코딩(서버 동적 발행 원칙).
- ❌ runAction 화이트리스트 밖 임의 동작.
- ❌ install.html 과잉 디자인.

## Golden Test 매핑
- **GT-client** *(미등록 — units.json·테스트 라벨 없음)*: executor 2단계 flush 순서. 전체 합류는 GT-E2E(`tests/e2e/test_e2e_cycle.py`, v1)·GT-E2E-v2(`tests/e2e/test_e2e_v2.py`).
- **GT-build**(`tests/unit/test_client_build.py`): 빌드 입력(`loader.ts` + 생성 `commands.d.ts`) 존재. 게이트 `check_loader_fresh`(bun 있을 때): 체크인된 `loader.v2.js`·`loader.v2.iife.js`가 `loader.ts` 빌드 결과와 같은지.
- bun 단위테스트: `client/ts/actions.test.ts`(DOM 액션·순차 실행기, 실제 튜토리얼 상점) · `dom_utils.test.ts`(`genSelector` 등).
