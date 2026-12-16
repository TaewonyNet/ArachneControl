# 17. Live Calibration — 액션 레시피 교정 (목표 모델)

**책임:** 북마크릿을 누르면 서버가 그 페이지를 **실시간 제어**해 **액션(click·drag·scroll…)으로
페이지를 변형**시키고, **변형된 상태에서 특정 목록을 추출**하는 **레시피**를 만들고 검증·저장한다.
이후 서버가 그 레시피를 재생해 실수집한다.
**해소:** 맹목적 단일-셀렉터 등록 → **"액션 시퀀스 → 추출"을 어드민에서 제어·검증**하는 교정 루프.

> `specs/16`(타입 커맨드) 위에 올라가며, 라이브 파이프 명령도 **타입 액션**으로 통일한다.

---

## 0. 핵심 개념

- **레시피(recipe)** = `[변형 액션…] → [추출]` 의 이름붙은 시퀀스. **site_id에 귀속, 사이트당 여러 개.**
  (같은 사이트라도 "랭킹 목록"·"댓글 목록" 등 추출이 다를 수 있음.)
- **교정 세션** = op 1:1(운영자/북마크릿당 동시 1개). 교정 중 fast 폴링, 이탈 시 느린 하트비트(죽지 않음).
- **제스처 역할 분리:** **드래그 = 변형 액션 전용**(슬라이더·정렬·패널). **클릭 = 변형 액션 + 추출 앵커 겸용.**
- **보안 경계(명문화):** 교정 액션은 **화이트리스트 어휘만**(아래 §2). `script`(eval) **금지**.
  폴링은 교정 중 + 어드민 활성 시에만. op 베어러·ADMIN_TOKEN 보안 모델 **그대로 유지**.

## 1. 한눈에 보는 흐름

```
[북마크릿 클릭] → 연결(🟢, fast/slow 하트비트)
       │
[타임라인 구성] 어드민에서 단계 추가(클릭-픽으로 셀렉터 자동 / 직접 입력). ↑↓·수정·삭제
       │  (기록 모드=제스처 자동 단계화는 Phase 6 후보)
[단계별 테스트] 서버가 그 액션만 재생 → loader 실행 → 행위 검증 회신(✅/❌·DOM 변화)
       │
[전체 재생] 변형 시퀀스 끝까지 → 추출 단계의 '목록' 즉시 미리보기
       │
[이름 붙여 저장] recipe(site_id, name, steps, extract)
       │
[실수집] 서버가 op+recipe_id 재생 → 변형 → extract → collect
```

## 2. 타입 액션 어휘 (Pydantic union → 검증·발행)

| action | args | 변형/추출 |
|---|---|---|
| `click` | `{selector}` | 변형(또는 추출 앵커) |
| `drag` | `{from_sel?, to_sel?, from_xy?, to_xy?}` | 변형 |
| `scroll` | `{to: "bottom" \| selector, by?: px}` | 변형 |
| `hover` | `{selector}` | 변형 |
| `wait` | `{ms?: int, until?: selector}` | 변형 |
| `swipe` | `{selector, direction, times, distance?}` | 변형(슬라이딩 리스트/캐러셀 N회) |
| `type` | `{selector, text, submit?: bool}` | 변형 — input/textarea/contenteditable에 텍스트 입력(v1.4.0) |
| `extract` | `{selector, fields[]}` | **추출(terminal)** |
| `read_clipboard` | `{}` | **추출(terminal, 실험적)** — `navigator.clipboard.readText()` 회신. 권한 사전승인+탭 포커스 필요 |
| `fetch_image` | `{selector, last?: bool}` | **추출(terminal, 실험적)** — `<img>` src를 세션 쿠키 포함 fetch(이미지 한정 아님) → `<img>` GET 비콘 청크 업로드(`GET /api/v1/blob-chunk.json`), `blob_id` 회신. `last:true`면 매칭 요소 중 마지막(문서 순서)을 대상으로 |
| `frame_extract` | `{url, selector, fields[], wait_ms?}` | **추출(terminal)** — 같은 출처 상세를 숨김 iframe으로(`specs/22`, v1.1.0) |
| `frame_tour` | `{urls[], selector, fields[], dwell_ms?, wait_ms?}` | **추출(terminal)** — 전면 iframe 하나로 여러 상세 순차 순회(`specs/22`, v1.1.0) |
| `observe` | `{}` | **조회(읽기 전용)** — 제목·주소·반복 요소 묶음·버튼·입력칸 후보와 셀렉터 요약(`dom_utils.ts:summarizePage`). 에이전트(MCP)용 — UI 타임라인엔 없음(`ui/ts/schema.ts`) |

- 단일 진실원 = Python Pydantic `Action` union(`domain/actions.py`) → 발행 전 `parse_action` 검증. 여러 단계는 `parse_steps`(비면 거부, `MAX_STEPS`=20 초과 거부, 하나라도 틀리면 전부 거부 — `StepsError`) — `POST /agent/replay`와 MCP `run_recipe`가 공유.
- `script` 등 비-화이트리스트는 교정에서 **거부**(422, 경계). 허용 = `ALLOWED_ACTIONS`(13종, `observe` 포함).
- **`frame_extract`/`frame_tour`(iframe 페이지 제어)**: 최상위 문서 이동 없이 같은 출처 상세를 추출해 세션 비단절. cross-origin은 클라·서버 이중 거부(`specs/22`).
- **`type`(D-type-action, v1.4.0)**: input/textarea는 네이티브 값 setter + `input`/`change` 이벤트로,
  contenteditable은 `document.execCommand("insertText")`(폴백: textContent+InputEvent)로 값을 채운다 —
  React 등 프레임워크의 controlled input도 실제 상태가 갱신되도록. `submit:true`면 대상 요소에
  Enter 키 이벤트(keydown/keypress/keyup)를 추가 디스패치(채팅형 UI의 일반적 전송 트리거). 여전히
  `script`/`eval`은 노출하지 않는다 — 텍스트는 값으로만 주입되고 코드로 실행되지 않는다(교정 경계 유지).
- **`fetch_image`(실험적, D-fetch-image·D-blob-chunk)**: 로그인 세션에 묶여 URL만으로는 제3자가
  접근할 수 없는 바이너리(이미지 한정 아님 — `img` 요소의 `src`만 있으면 됨, 예: 서명된 애셋 URL)
  를 가져오기 위한 경로. 로더가 이미 인증된 페이지 컨텍스트 안에서
  `fetch(imgEl.src, {credentials:"include"})`를 실행하므로 쿠키가 자동으로 실린다 — 받은 바이트는
  **항상** base64 청크로 나눠 `<img src>` GET 비콘(`GET /api/v1/blob-chunk.json?op=&upload_id=&idx=&total=&content_type=&data=`)
  으로 서버에 전송하고(실측: connect-src가 fetch를 막아도 img-src는 여는 사이트가 흔함), 서버는
  `idx`/`total`로 재조립해(`BlobStore.add_chunk`) op-스코프 임시 블롭 스토어(휘발성, TTL 10분,
  `adapters/blob_store.py`)에 보관 후 `blob_id`를 `last_result`에 기록한다. 운영자/브리지는
  `GET /agent/blob/{blob_id}?op=`(admin 인증)로 내려받는다. (`POST /agent/blob`도 서버엔 무인증으로
  남아있지만 로더는 호출하지 않음 — 직접 API 클라이언트·향후 확장 브리지 전용, `specs/23` §4.)

## 3. 행위 검증 (각 액션 실행 후 회신)

| action | 검증 신호 |
|---|---|
| click | `found`(요소 수) · `dom_delta`(클릭 후 MutationObserver 변화 수) |
| drag | `moved`(대상 bbox 이동 Δ) / `dropped` |
| scroll | `scroll_delta` · `new_nodes`(증가 요소 수) |
| hover | `child_delta`(하위 노출 수) |
| wait | `satisfied` |
| swipe | `scroll_delta` · `scroll_left` · `times` |
| type | `found`(대상 요소 발견 여부) · `submitted`(Enter 디스패치 여부) |
| extract | `count`(매칭 요소 수) · `items`(추출 값 수) · `sample`(값 목록, 최대 `EXTRACT_MAX_VALUES`=200 — `client/ts/actions.ts`) |
| read_clipboard | `ok` · `text`(성공 시) 또는 `error`(실패 시) · `focused`(호출 시점 탭 포커스 여부) |
| fetch_image | (성공 시 서버가 업로드 처리 중 직접 기록) `ok` · `blob_id` · `content_type` · `size`(조립된 바이트 수 — 단일 `POST /agent/blob`·청크 `blob-chunk.json` 경로 모두) — 실패 시에만 클라가 `ok:false` · `error` 회신 |

→ "클릭이 진짜 먹었나"를 **DOM 변화로 증명**. 어드민에 ✅/❌ + 변화 표시.

## 4. 라이브 파이프(타입 액션 통일)

| 메서드 | 경로 | 역할 |
|---|---|---|
| GET | `/agent/poll.js?op=&cb=` | (loader) 대기 액션 JSONP 수신. 대기 없고 어드민 이탈이면 `{cmd:"idle"}` |
| POST | `/agent/action?op=` | (UI) 타입 액션 1개 투입(검증 후 큐 적재). `frame_*`는 서버 origin 검사(`_check_frame_origin` → `domain/actions.frame_origin_violation`, MCP와 공유, `specs/22 §6`) |
| POST | `/agent/replay?op=` | (UI "전체 재생") body `{steps:[…]}` — `parse_steps`로 전부 검증 후 한 번에 큐 적재(하나라도 틀리면 422, 아무것도 안 넣음) → `{queued, op, actions}` |
| GET | `/api/v1/action-result.json?envelope=` | (loader) 액션 실행 + 행위 검증 결과 회신. **`extract` 결과는 `collections`에도 1건 저장**(stored, `stage=action`, `payload={source:"extract", count, items}`, target=회신 `u`의 호스트 — 주소가 없으면 저장 안 함) |
| GET | `/api/v1/blob-chunk.json?op=&upload_id=&idx=&total=&content_type=&data=` | (loader) `fetch_image` 청크 업로드(`<img src>` GET 비콘, action-result와 동일 신뢰 경계) — 로더가 실제로 쓰는 경로 |
| POST | `/agent/blob?op=` | (직접 API 클라이언트) 바이너리 직접 업로드(공개, action-result와 동일 신뢰 경계) — 로더는 호출하지 않음, 향후 확장 브리지 전용(`specs/23`) |
| GET | `/agent/blob/{blob_id}?op=` | (운영자/브리지) 업로드된 블롭 내려받기(admin 인증) |
| GET | `/agent/session?op=` | (UI) 연결·최신 검증·`last_extract`·규칙·히스토리. **호출이 admin_active 갱신** |

- **fast/slow 하트비트(절대 죽지 않음):** loader는 항상 폴링하되, `idle` 수신 시 **느린 하트비트
  (20s, `loader.ts:POLL_SLOW`)**로 전환, 명령/어드민 복귀 시 **fast(2s)**. `setTimeout` 체이닝 + `onerror` 재예약으로
  끊기지 않음. (이전 `stop`→`clearInterval` 영구중단 버그 해소 — 관리자 탭 백그라운드 스로틀)
- **대기 명령은 절대 드롭 안 함**: poll은 먼저 drain, 명령 없을 때만 `idle`. MCP 에이전트가 점유한 op도 '어드민 활성'으로 본다(`mcp_holds`).
- **순차 실행(로더):** 한 번의 폴링으로 여러 액션이 와도 `createActionRunner`(`client/ts/actions.ts`)가 받은 순서대로 하나씩 실행하고, 앞 액션의 결과 비콘이 서버에 닿은 뒤 다음을 시작한다(결과 덮어쓰기 방지).
- **연결 판정:** `last_poll` 30s 이내 → `connected`(`session_registry.CONNECTED_WINDOW_SECONDS`). 느린 폴링(20s)보다 길게 둬 폴링 사이에 끊김으로 깜빡이지 않게 한다. admin 이탈 임계 10s(탭 전환 흡수).
- **세션 만료 청소(인메모리 누수 방지):** `SessionRegistry`는 `SESSION_TTL_SECONDS`(1800s) 초과 무활동 세션을 제거한다. 청소는 `drain`(loader 폴링)뿐 아니라 **`status`(어드민 폴링)에서도** 60s 간격으로 트리거 — 모든 loader가 이탈해 drain이 끊겨도 어드민이 폴링하는 한 evict가 지속(전수 리뷰 반영).
- **로깅(강제):** poll·session·action을 INFO 로깅 → WebUI 로그 탭/서버 로그에서 op 추적·진단.

## 5. 레시피 저장·재생

```
recipes(recipe_id PK, site_id, host, name, steps_json, extract_json, created_by_op, updated_at)
```
| 메서드 | 경로 | 역할 |
|---|---|---|
| POST | `/agent/recipes?op=` | 저장/갱신(recipe_id 있으면 update). `host` 주면 site_id 해석 + 적용대상 라벨 |
| GET | `/agent/recipes?site_id=` | 레시피 목록(사이트당 N). `site_id` 생략 시 전체 |
| GET | `/agent/recipes/{id}` | 단건 |
| DELETE | `/agent/recipes/{id}` | 삭제 |

- **host = 적용 대상 라벨**(사람이 보는 호스트), **site_id = 불투명 merge 키**(host→resolve_site).
- **실수집:** op+선택 recipe의 steps를 순차 발행 → loader가 변형 후 extract → action-result 회신(서버가 `collections`에 저장).
- 저장 시 각 step은 `parse_action`으로 검증(422). `recipe_id` 미지정이면 `r_` + 12hex 발급.

## 6. UI — 교정 콘솔 (어드민 창에서 제어)

- **op 선택기**: 교정 대상 북마크릿(op) 드롭다운 + localStorage 복원 → 새로고침 후 재연결.
- **ADMIN_TOKEN 영속(외부 노출 시 1회 입력)**: 컨트롤러는 토큰을 매 요청/매 URL로 다시
  받지 않는다. 구현 계약 —
  - URL `?token=`로 전달되면 `localStorage["arachne_admin_token"]`에 **저장(setItem)**.
  - **저장 직후 URL에서 `token=`을 제거**(`history.replaceState`) — 주소창·브라우저 히스토리·
    터널/프록시 access log에 토큰이 잔존하지 않게 한다(유출 방지, 보안 필수).
  - 페이지 로드 시 `URL ?token=` → 없으면 **localStorage 복원(getItem)** 순으로 토큰 결정.
  - **입력 UI**: 헤더에 `#token-input`(password) + **[저장]**(`saveTokenUi`: setItem 후 적용)·
    **[비우기]**(`clearTokenUi`: removeItem) — URL 없이도 "1회 입력"으로 영속. 입력칸은 현재 토큰 prefill.
  - 모든 admin 호출은 `tokHeaders()`로 `X-Admin-Token` 헤더에 자동 첨부(베어러 모델 유지). 주소(`?token=`)에는
    싣지 않는다 — 접근 로그·브라우저 기록 유출 방지(v1.4). 바이너리 다운로드도 헤더로 받아 object URL 로 보여 준다.
  - localStorage 접근은 try/catch(시크릿모드/차단 대비).
  - 토큰은 **컨트롤러(WebUI)에만** 존재 — `op_id`와 달리 **북마크릿/로더엔 절대 넣지 않는다**
    (북마크릿은 타겟 사이트 컨텍스트 실행 → 토큰 유출). 근거: 95_MANUAL §"외부 노출 시 인증".
  - 구현: `src/arachne/ui/ts/app.ts`(→ tsc → `ui/app.js`), 서빙 `api/v1/ui.py`(`/ui`, `/ui/{name}` — `ENABLE_UI`로 on/off).
  - 검증: **GT-ui-token** + verify.py `check_ui_token_persist`(`ui/ts/app.ts`에 setItem·getItem·tokHeaders 강제, 주소에 토큰 붙이기 금지)
    + `check_token_not_in_client`(클라 산출물에 토큰 키/ADMIN_TOKEN 미임베드 강제).
- **액션 타임라인**: 단계마다 **↑/↓(순서)·드래그 재정렬·테스트·인라인 수정·복제·삭제**. 변형/추출(목록)
  구분 표기·추출 초록 강조. `[전체 재생]` → `last_extract` 미리보기 + "결과가 대상 페이지에 표시됨" 안내.
- ✅ **필드 스키마 표준화(v1.3.0, `ACTION_SCHEMA` — `src/arachne/ui/ts/schema.ts`, 필드 타입은 `actions.gen.d.ts`로 서버 Pydantic에서 생성):** 폼 렌더링·payload 생성·기존 값 복원이
  액션당 하나의 스키마 엔트리(필드 정의 + `toPayload`/`fromPayload`)에서 나온다(구 `stepFormSpec`/
  `buildStep`/`stepToForm` 3분기 → 통합). 타입별 위젯(enum=세그먼트, tags=칩, urllist=textarea,
  selector=인라인 픽 버튼)이 "또는" 의미(예: scroll의 bottom/selector/px)를 텍스트 설명이 아니라
  UI 구조로 표현. "빠른 시작" 프리셋 3종 제공. UX 검토(클릭 이동 입력 마찰) 반영.
- **추출 선택(클릭-픽)**: 클릭 앵커 → **패턴 일반화 + (사다리/제외는 향후)**. 여러 셀렉터 필드가 있는
  액션(drag의 from_sel/to_sel 등)은 필드별 "🎯 픽" 버튼으로 무장(armPickFor) — 캡처 결과가 무장된
  필드로 자동 채워진다. 픽 직후 `window.opener.focus()`로 관리자 창에 자동 복귀(가능한 경우).
- **레시피**: 목록에 **적용 대상(host)+site_id** 명시, `[불러오기]`(타임라인 로드·같은 레시피 갱신)·`[삭제]`.

## 7. 실 공개 사이트 — 공개 URL 필수 (★ PNA)
- 브라우저 **Private Network Access**가 *공개 페이지 → localhost* 리소스 로드를 차단(CSP·
  self-signed 무관). → 실 사이트엔 **공개 URL(cloudflared 터널/배포) 필수**(`D-pna`).
- 실측: cloudflared 공개 URL로 실 m.news.nate.com 수집 성공(47건). 자동화 `pytest -m live`.

## 8. Golden Test
- **GT-action**: 타입 액션 enqueue→poll→실행→**행위 검증** 회신(+ swipe로 슬라이딩 리스트) + script 422 + extract 회신의 `collections` 저장(`test_calibrate.py::test_extract_result_saved_to_collections_GT_action`).
- **GT-recipe**: 사이트당 다중·단건·**host 저장·삭제**·7종 액션 복합 라운드트립 + `POST /agent/replay` 원자적 투입.
- **GT-pipe**: 투입→폴링→결과→세션·히스토리 + **다중 액션 순서 보존**.
- **GT-calib**(실브라우저): 로더 주입→폴링 실행→검증→extract 미리보기. **GT-uistep**(bun, `src/arachne/ui/ts/schema.test.ts`): UI
  `ACTION_SCHEMA`(`observe` 뺀 12종 액션의 toPayload/fromPayload 왕복 + 필드 정의 + stepArgSummary 경고 로직).
- **GT-https·GT-tunnel**: self-signed 인증서 + cloudflared URL 파싱. **(live)** 서버+터널+실 네이트.
- **GT-blob**(`tests/integration/test_blob.py`): `POST /agent/blob` 직접 업로드→조회 왕복, op-스코프
  거부, 404, 413. **GT-blob-store**(`tests/unit/test_blob_store.py`): `BlobStore.add_chunk` 청크
  재조립 단위테스트(정상·순서 뒤바뀜·op 불일치·손상 base64·용량 초과·`total` 불일치 회귀).
- **GT-csp-inline**(`tests/e2e/test_e2e_inline_bookmarklet_csp.py`, 실브라우저+로컬 CSP 픽스처):
  인라인 북마크릿의 한계(로더는 뜨나 폴링은 막힘) + 워치독(`alert`)·배너(`#__arachne_connfail`)
  검증(`D-csp-script-src`). `fetch_image` 청크 업로드가 `connect-src` 제한 하에서도 동작함은
  로컬 검증됐으나(실브라우저 픽스처) 이 저장소엔 별도 Golden Test로 등록돼 있지 않음 —
  `GT-blob`/`GT-blob-store`가 서버 측(재조립·저장) 로직을 커버.
- **GT-ui-token**(실브라우저): URL `?token=` 1회 → localStorage 저장 → URL 없이 재방문 시
  복원·자동 첨부로 admin 200, 저장본 제거 시 401(영속이 유일 출처임을 증명).
  - **URL 제거**: `?token=` 진입 후 `page.url`에 토큰 미잔존(주소창·로그 유출 방지).
  - **버튼 왕복**: `#token-input` 입력→[저장]→재방문 admin 200, [비우기]→admin 401(실 입력 UX).

## Negative
- ❌ 교정에서 `script`/임의 eval 발행 ❌ site_id 제거(merge key 유지) ❌ 레시피를 site 1:1로 강제
- ❌ `stop`으로 로더 영구 정지(→ idle 하트비트) ❌ 대기 명령 드롭 ❌ 무타입 임시 명령(타입 액션 통일)
- ❌ 실 공개 사이트를 localhost 서버로 주입(PNA 차단 — 공개 URL 필수)
- ❌ ADMIN_TOKEN을 북마크릿/로더 등 **클라 산출물에 임베드**(타겟 사이트 노출 → `check_token_not_in_client` 적발)
- ❌ URL `?token=`을 그대로 방치(히스토리·로그 유출 → `replaceState`로 제거)
