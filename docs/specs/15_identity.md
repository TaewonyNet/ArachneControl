# 15. Identity & Correlation — 식별자 3종·상관(매개)

**책임:** 수집을 "하나의 주체"로 도메인 넘어 묶고(op), 세션·사이클 단위로 중간 데이터를 매개한다.
**모듈(신규):** `api/v1/identity.py`, `adapters/store`(operators·clients), 클라이언트 v1 로더(`identity.py:_build_loader_js` 템플릿) · v2 로더(`client/ts/loader.ts` → `client/loader.v2.js`).
**해소:** 재검토 #1·#2 + localStorage 도메인 격리 함정 + 중간 데이터 매개.

> 핵심: **식별자는 "저장소"가 아니라 역할별로 분리.** localStorage는 도메인별이라 통합 식별 불가 → 통합은 **북마크릿에 박힌 토큰(op)** 이 담당.

---

## 0. 식별자 3종과 매개(Correlation) 역할
| 식별자 | 범위 | 어디서 옴 | 무엇을 묶나(매개) | 합법성 |
|---|---|---|---|---|
| **`op_id`** (주체) | **도메인 무관** | 서버 발급 → **북마크릿에 박힘**(`?op=`) | 여러 도메인 수집을 **하나의 주체**로 | ✅ 토큰(지문 X) |
| **`client_id`** (세션) | 도메인별 | loader가 랜덤 생성·localStorage(GA식) | 같은 사이트 **재방문/세션** 내 사이클들 | ✅ 익명 랜덤 |
| **`task_id`** (사이클) | 1회 발행 | command 발급(uuid4) | 한 사이클의 **action↔script 2단계(중간 데이터)** | — 1회성 |

> **매개 흐름:** `op_id` ⊃ `client_id` ⊃ `task_id` ⊃ {action, script}.
> 중간 데이터(action)도 이 셋을 달고 오므로 어느 주체·세션·사이클인지 항상 묶인다.

---

## 1. op_id — 주체 토큰 (도메인 넘는 통합, **북마크릿 운반**)
> ★ 결정: **북마크릿만**(확장 미사용). 브라우저엔 도메인 공유 저장소가 없으므로(동일출처·파티셔닝),
> **도메인 무관 통합은 "op가 박힌 북마크릿"이 유일한 합법·무설치 수단**이다.

- **발급·저장처 = 북마크릿.** `POST /agent/operators`(관리 인증 — WebUI가 호출)가 op(`op_<24hex>`, `secrets.token_hex(12)`)를 박은 **개인 북마크릿**을 생성. 사용자가 북마크바에 둔다. op는 그 코드에 담겨 도메인을 건넌다.
  ```js
  javascript:(function(){var s=document.createElement('script');
   s.src='https://<server>/agent/loader.v2.js?op=op_a1b2c3...';document.body.appendChild(s);
   setTimeout(function(){ if(window.__arachneV2Loaded!==true){ alert('… CSP 우회형 북마크릿을 시도'); } },4000);})();
  ```
- **도메인 무관 통합:** 어느 타겟에서 실행해도 같은 op가 loader→collect로 전달 → `collections.op_id`로 **여러 도메인을 한 주체로**(= 목적).
- **미등록이면 새로 발급·저장(lazy):** 서버는 처음 보는 op_id를 **거부(404)하지 않고 `operators`에 자동 등록**(`register`). 즉 "발급=북마크릿 생성 시", "저장=서버 첫 수신 시 lazy".
- **op 누락 시 폴백(로더):** URL에 op가 없으면 loader가 localStorage(`arachne_op`)에서 찾고, 그것도 없으면 **새 op 생성·localStorage 저장**. ⚠️ **이 폴백 op는 도메인별(localStorage 격리)이라 도메인 통합 안 됨** — 통합하려면 **op 박힌 개인 북마크릿**을 써야 한다(한계 명시).
- **테스트 구분:** `op_test_*`를 박은 별도 북마크릿 → 테스트/운영자별 분리.
- **★ op 보간 새니타이즈(D-op-sanitize, 전수 리뷰):** `GET /agent/loader.js?op=`는 `op`를 **JS 본문에 보간**하므로, 서버가 화이트리스트 정규화(`^op_[a-f0-9]{1,64}$`, `_safe_op()`, 미일치 시 `unknown`)한 뒤 삽입한다 — `op`에 `';alert(1)//` 류를 넣는 반사형 JS 인젝션 차단. (v2 `loader.v2.js`는 op를 본문에 주입하지 않고 클라가 자기 `src`에서 파싱하므로 무관.)

> **한계(정직):** 도메인 무관 확정은 *op 박힌 북마크릿 사용 시에만* 성립. 새 기기/새 북마크릿을 받으면 그때 op가 정해진다. "저장소에 한 번 넣고 모든 도메인 자동"은 확장(extension)에서만 가능 → 향후(Phase 4).

## 2. client_id — 도메인별 세션 (GA식, 지문 미사용)
```js
let cid = localStorage.getItem('arachne_cid');
if (!cid) {
  const r = crypto.getRandomValues(new Uint8Array(8));
  cid = 'c_' + [...r].map(b=>b.toString(16).padStart(2,'0')).join('') + '.' + Date.now();
  localStorage.setItem('arachne_cid', cid);   // 도메인별(= GA _ga). 통합 식별 아님
}
```
- 같은 사이트 재방문 인식·세션 매개용. **지문 미수집**(법적 리스크 회피).
- ℹ️ **R-g 명료화:** 같은 브라우저라도 도메인이 다르면 client_id가 다르다(localStorage 격리) → `clients`에 **한 브라우저가 도메인마다 행 1개**(중복 아님, 설계대로). 주체 통합은 `op_id`가 담당.

## 3. task_id — 사이클 (중간↔최종 매개)
- command 발급 uuid4. action·script 2단계가 **같은 task_id**를 공유 → 중간(action)/최종(script) 묶음(`specs/10`,`20`,`00 §4.3`).

---

## 4. 라우트 Contract
### `POST /agent/operators` — op 발급(설치)
- **관리 인증 필요**(`require_admin`). 요청 `{label?}` → **200** `{op_id, bookmarklet, bookmarklet_inline}`. `bookmarklet`=일반형(`<script src>`로 `loader.v2.js` 로드 + 4초 워치독), `bookmarklet_inline`=CSP 우회형(로더 전체를 본문에 직접 실행 — `D-csp-script-src`, `docs/00_ARCHITECTURE.md`). `operators` 등록. WebUI(`/ui`)가 호출해 개인 북마크릿 생성.
- `GET /agent/operators`(admin 인증) — `{operators:[…]}`, 각 항목에 동일하게 `bookmarklet`/`bookmarklet_inline` 첨부.
- `PATCH /agent/operators/{op_id}`(admin) — `{label}`로 라벨 수정(없으면 404). `DELETE /agent/operators/{op_id}`(admin) — 북마크릿 삭제(수집 데이터·레시피는 보존) → `{op_id, removed}`.

### `GET /agent/loader.js?op=<op_id>`  (v1 진입점 — 현재 북마크릿은 v2 `loader.v2.js`를 로드, `specs/16`·`50`)
- 실행기 번들(JS, `application/javascript`) 반환. **op·서버 오리진을 JS에 주입**.
- **op 미등록이어도 404 아님** — loader가 register하면 서버가 lazy 등록(§1).
- loader 동작: ① op 확보(URL → localStorage → 신규생성, §1 폴백) → ② client_id 확보(§2) → ③ `POST /agent/register` → ④ `GET /agent/payload` → ⑤ actions/script → ⑥ collect(op_id·client_id·task_id 동봉).

### `POST /agent/register`
- 요청 `{op_id, client_id, client_meta{ua,lang,tz}}` → **200** `{op_id, client_id, is_new, seen_count, first_seen, last_seen, personalization:{}}`.
- **lazy 등록:** `op_id`가 `operators`에 없으면 **새로 생성·저장**(미등록 거부 안 함). `clients`도 upsert(재방문 seen_count++).

### `GET /agent/profile?op=<op_id>` — 주체 단위 개인화/집계 (도메인 넘어)
- **200** `{op_id, domains:[...], collection_count, first_seen, last_seen}` — **op 주체가 여러 도메인서 모은 현황**(= "하나의 주체로 수집" 뷰). 미등록 404.

### 정적 서빙
- `GET /agent/install.html` — 정적 안내 문구만("`POST /agent/operators`로 발급"). op 북마크릿 생성은 WebUI가 한다.

---

## 5. 데이터 모델
**operators**: `op_id PK · label · created_at · last_seen`
**clients**: `client_id PK · op_id · ua · first_seen · last_seen · seen_count` (도메인별 세션)
**collections**(+필드): `op_id`, `client_id`, `task_id`, `stage` … (인덱스: op_id, client_id, task_id)
> 귀속/매개: `op_id`(주체) → `client_id`(세션) → `task_id`(사이클) → stage(중간/최종).

## 6. 주체 집계 / 개인화 (R-h)
- **1차 = "개인화"가 아니라 "주체 집계·식별"**: `op_id`로 **도메인 넘는 집계·조회**(profile). 맞춤 발급(payload가 op별로 달라짐)은 아직 아님.
- 향후: profile에 op별 맞춤 발급(선호 타겟/스크립트) — payload 발급이 op_id를 받아 개인화(`specs/10` 확장).

## 7. 프라이버시/법적 (`specs/08`)
- **지문(fingerprint) 미사용** — 통합은 토큰이 하므로 불필요. UA/화면/TZ 해시 금지(GDPR·ePrivacy·PIPA 회피).
- `op_id`=내부 발급 토큰(개인정보 아님), `client_id`=익명 랜덤. `client_meta`는 컨텍스트(메타)일 뿐 식별 결합 안 함.

## Negative (하지 말 것)
- ❌ 브라우저 지문 수집/해시 ❌ **op 통합을 localStorage 폴백에 의존**(도메인별이라 통합 안 됨 — 통합은 북마크릿 op만)
- ❌ client_id 매 호출 새로 생성 ❌ op_id를 client_meta처럼 비식별 취급(주체 키임) ❌ 미등록 op를 404 거부(lazy 등록).

## Golden Test 매핑
- **GT-loader**: `loader.js?op=` → 200·`application/javascript`. **미등록 op도 200**(서버 lazy 등록). op 누락 시 폴백 op 생성.
- **GT-register**: 신규 op/client 등록(is_new=true,seen_count=1), 재등록 seen_count++ (전역 저장).
- **GT-correlate**: 서로 다른 두 target에서 같은 op로 수집 → `profile?op=`가 **두 도메인 모두**를 한 주체로 집계. ★도메인 넘는 통합 증명.
> 테스트에 `GT-loader`·`GT-register`·`GT-correlate` 라벨.
