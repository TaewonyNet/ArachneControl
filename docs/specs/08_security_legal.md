# 08. Security & Legal — 보안 경계 · 실타겟 법적 가드

**책임:** 1차 보안 경계와 실타겟(m.nate.com) 수집의 법적/운영 가드를 정의.
**해소:** 리뷰 A8·B1·B4 + 전수 리뷰 P1(토큰 인증·죽은 코드 제거·rate-limit).

---

## 1. 보안 경계
| 항목 | 정책 | 향후 |
|---|---|---|
| **관리 인증** | **Jupyter식 토큰 — 기본 ON**(§5, D-auth-token). 미설정 시 기동 시 자동 생성. `/ui` 셸은 admin 라우터 밖(`api/v1/ui.py`, 정적 파일·비밀 없음)이라 무가드, `_AUTH_EXEMPT_PATHS`는 현재 빈 집합. `/mcp`도 같은 토큰(헤더만, §5). 비교 timing-safe | OAuth/SSO |
| **토큰 노출** | 토큰은 **콘솔(stdout) 전용** — LOG_BUFFER/`/admin/logs` 미노출(회수 방지, D-token-priority) | 시크릿 매니저 |
| 페이로드 서명 `sig` | **제거**(死코드, §6 D-hmac-drop) — 선언만 있고 서명/검증 0 | 필요 시 *실구현*으로 재도입 |
| 타겟 인가 | `TARGETS` 화이트리스트(미등록 404) | 도메인 정책 |
| **클라 `script`(eval)** | **기본 차단**(D-script-optin). 로더 `src`에 `?allowScript=1` opt-in 시에만 실행 | 샌드박스·CSP nonce |
| **`read_clipboard` 액션(실험적)** | 클립보드 읽기는 `?requestClipboard=1` opt-in 시에만 시작 시 권한 프롬프트 유도(D-read-clipboard) — 승인은 전적으로 사람의 클릭, 자동화 우회 불가 | 브라우저 clipboard-read 권한 |
| **`fetch_image` 액션(실험적)** | 로더가 쿠키 포함 fetch(이미지 한정 아님) → `<img src>` GET 비콘 청크 업로드(`GET /api/v1/blob-chunk.json`, D-blob-chunk) → 회수는 `GET /agent/blob/{id}`(admin 인증) 전용(D-fetch-image) | op-스코프 + TTL 10분 휘발성 저장 |
| **클라 `beacon` 대상** | 송출 `to`를 **서버 오리진으로 제한**(D-beacon-origin) — 임의 외부 exfil 차단 | op-바운드 대상 |
| **`loader.js?op=` 보간** | `op` 화이트리스트 정규화(`^op_[a-f0-9]{1,64}$`, `identity.py:_OP_RE`, D-op-sanitize) — 반사형 JS 인젝션 차단 | — |
| `new Function` 실행 | 서버 화이트리스트 타겟 스크립트만(v1) / v2는 opt-in `script`만 | 샌드박스·CSP nonce |
| **CORS** (★A8) | `allow_credentials=False` + `allow_origins`=명시/`["*"]`. **둘 동시 금지** | 출처 화이트리스트 |
| **Rate-limit** | ✅ 구현(§7) — 전 엔드포인트 IP/op별 throttle(`/health` 면제) | 분산 레이트리밋 |
| **데이터 읽기 인증** | 의도적 무인증(§7) — `/api/v1/collect/{task_id}`·`sync.js`는 UUID/op 비밀성 의존 | op 바운드 인가 |
| 입력 검증 | 봉투 Pydantic 검증, 422 사유 로깅 + 봉투 256KB 상한(`collect.py:MAX_ENVELOPE_BYTES`) | 스키마 강화 |
| 로그 | 민감정보 마스킹(`specs/06`) | 감사 로그 |

## 2. 실타겟 수집 법적/운영 가드 (★ D-nate-legal — m.nate.com)
실타겟 1회 수집은 **운영 게이트**(사람 트리거)에서만. 코어 CI는 로컬 픽스처만.
- **수동 트리거:** `@pytest.mark.live` + 명시 실행(`-m live`). 자동/스케줄 수집 금지.
- **robots.txt 확인:** 수집 전 `https://m.news.nate.com/robots.txt`의 `/rank/`·`/view/` 허용 여부 확인. 불허 시 중단·기록.
- **레이트리밋:** `RATE_LIMIT_RPS=1.0`(초당 1요청 이하). 페이지네이션·기사 진입 사이 ≥1s 지연.
- **수집 범위 최소화(저작권/PII):** 저장은 **순위·제목·url 위주**. 기사 **본문(article_body)은 옵션**·길이 제한(예: 500자)·원문 재배포 금지(내부 분석용).
- **식별/매너:** User-Agent에 식별 가능 문자열 권장, 과도 동시성 금지(단일 세션).
- **책임:** 실타겟 ToS 준수 책임은 운영자(사람 승인 시점에 확인).

## 3. 데이터 보존/개인정보 (B4)
- 수집 데이터는 로컬 DB에만. 개인정보(기사 본문 내 실명 등) 최소 수집·내부 한정.
- ✅ **보존정책(v1.2.0, D-retention):** `RETENTION_DAYS`(기본 `0`=무제한 보존, 현 동작과 동일 —
  자동 삭제는 명시 opt-in). `N>0` 설정 시 `received_at` 기준 `N`일 지난 `collections` 레코드를
  기동 즉시 1회 + 매일(`background_retention_worker`) 자동 정리. 음수/파싱불가 값은 검증기가
  `0`으로 안전 폴백(오타로 전체 데이터가 삭제되는 사고 방지). 수동 실행은
  `POST /admin/retention/purge?days=N`(관리 인증, `days` 생략 시 서버 설정값 사용).
  `sites`/`operators` 등 메타데이터는 대상 아님(수집 데이터만).

## 4. 브라우저 식별자 프라이버시 (`specs/15` client_id) — GA 방식
- **핑거프린팅 미사용**(GA 동일): UA/화면/TZ 등 지문 **수집·해시 금지**. client_id는 **무의미 랜덤값** + localStorage.
  → GDPR·ePrivacy·PIPA의 핑거프린팅 규제 리스크 **회피**(이것이 GA 채택 이유).
- localStorage 랜덤 식별자(=유사 쿠키)도 실서비스화 시 **고지·동의** 게이트(P2). 1차는 내부.
- `ua`는 요청 헤더(지문 아님)지만 로그 마스킹(`specs/06`).

## 5. 관리 토큰 인증 — Jupyter 방식 (★ D-auth-token, 기본 ON·secure-by-default)

현 `require_admin`은 **fail-open**(토큰 미설정=무인증)이라 외부 노출 시 사고 위험. Jupyter
notebook과 동일하게 **인증을 기본 켜고**, 운영자가 토큰을 몰라도 쓰게 한다.

**기동 시 토큰 결정(우선순위):**
1. `ADMIN_TOKEN` env 설정(비어있지 않음) → 그 값 사용(운영자 관리·재시작 간 안정).
2. 미설정 → 기동 시 **랜덤 토큰 자동 생성**(`secrets.token_urlsafe(24)`), 메모리 보관.
3. 명시적 비활성 `ARACHNE_DISABLE_AUTH=1` → 무인증(신뢰된 로컬용). 단 **기동 시 경고 로그 필수**.

**기동 로그(Jupyter식 접속 URL 출력):**
```
🔑 Arachne WebUI:  http://127.0.0.1:8000/ui?token=<effective-token>
   (토큰 고정: ADMIN_TOKEN env. 무인증: ARACHNE_DISABLE_AUTH=1)
```
- `ENABLE_UI=0`(헤드리스)이면 URL 대신 `🔑 Arachne 관리 토큰(WebUI 꺼짐 — API·MCP 용): <token>`만 출력(`main.py` lifespan).
- `require_admin`은 raw `settings.ADMIN_TOKEN`이 아니라 **effective token**(설정값 또는 생성값)을 검사.
  헤더 `X-Admin-Token` 또는 `?token=`로 일치(기존 메커니즘 유지). `/mcp`는 `Authorization: Bearer <token>` 또는 `X-Admin-Token` 헤더만 받는다(`?token=` 불허 — 접근 로그 잔존, `main.py:_mcp_request_authorized`).
- WebUI는 이 URL 1회 클릭 → localStorage 영속(`specs/17 §6`)으로 이후 자동 인증. **"1회 입력" 완성.**
- 자동 생성 토큰은 **재시작 시 갱신**(Jupyter 동일). 안정 토큰이 필요하면 `ADMIN_TOKEN` 설정.
- 비-localhost(`0.0.0.0`) 바인딩 + `ARACHNE_DISABLE_AUTH` → **경고 강조**(공개 무인증 위험). *미구현:* 현재는 바인딩과 무관하게 `⚠ 관리 인증 비활성(ARACHNE_DISABLE_AUTH) — 외부 노출 금지` 경고 1줄만 남긴다(`main.py` lifespan).

### 5.1 하드닝 (전수 리뷰 반영 — D-token-priority·D-auth-uifree)
- **우선순위 단일화(`effective_admin_token()`):** ① `ADMIN_TOKEN`(명시) → ② `DISABLE_AUTH=1`이면 `None`(무인증) → ③ 자동 생성. **ADMIN_TOKEN이 DISABLE_AUTH보다 우선**(fail-secure). `require_admin`의 ad-hoc 재정의 분기 제거(두 함수 상반 결정 모순 해소).
- **timing-safe 비교:** `secrets.compare_digest(provided, expected)` — 일반 `!=` 금지.
- **토큰 비유출:** effective 토큰은 `print()`(콘솔)로만 출력. `logger`(LOG_BUFFER 부착)로 흘리지 않는다 → `/admin/logs`로 회수 불가(§1 토큰 노출).
- **면제 경로 정식화(D-auth-uifree):** `/ui`(WebUI 셸, 정적 파일만)는 이제 admin 라우터 밖 `api/v1/ui.py` 라우터라 `require_admin`을 타지 않는다(`_AUTH_EXEMPT_PATHS`는 빈 집합으로 남음). **구 `_patch_auth()` import-시점 monkeypatch 폐기** — 인증 정합성이 임포트 순서·`sys.modules` 순회에 의존하지 않는다.
- **빈 플래그 정규화(D-flag-normalize):** `ARACHNE_DISABLE_AUTH=`(값 없음)은 `False`로 정규화 — 기동 크래시 방지(`specs/05`).

## 6. 죽은 보안 코드 제거 (★ D-hmac-drop)

`HMAC_SECRET`(`config.py`)·`sig` 필드(`TaskPayload`·`CollectionEnvelope`·`CollectionRecord`)는
**선언만 있고 서명/검증 코드가 0건** → 거짓 안전감. **제거한다.**
- 제거: `Settings.HMAC_SECRET`, `schemas`의 `sig`/`TaskPayload.sig`/`CollectionRecord.sig`.
- 하위호환: `sig`는 항상 optional·null이었고 의미 있는 값을 보낸 클라 없음. Pydantic `extra` 기본
  무시로 구 클라가 `sig` 동봉해도 무해.
- 무결성이 **실제 필요해질 때** HMAC을 *서명·검증·테스트가 있는 실기능*으로 재도입(선점 금지).

## 7. Rate-limit · 데이터 읽기 인증

- ✅ **Rate-limit(v1.2.0, `adapters/rate_limit.py::RateLimitMiddleware`):** 전 엔드포인트에
  고정 윈도(60s) 상한(기본 `RATE_LIMIT_PER_MINUTE=600`, `RATE_LIMIT_ENABLED=1` 기본 ON).
  버킷: `?op=` 가 있으면 **op 버킷(상한 = limit) + 그 IP 의 op 트래픽 버킷(상한 = limit × 5)**, 없으면 IP 버킷
  (상한 = limit). 예전에는 op 가 있으면 op 버킷만 세서 `?op=` 를 요청마다 바꾸면 무한 우회가 됐다(v1.4 수정, 감사 M1).
  cloudflared 터널·로컬 리버스 프록시 뒤에서는 모든 요청이 루프백에서 오므로 **루프백 peer 에 한해서만**
  `CF-Connecting-IP`/`X-Forwarded-For` 첫 값을 실제 IP 로 쓴다(외부가 보낸 헤더는 무시).
  초과 시 `429` + `Retry-After`, `rate_limited` 카운터 증가(`/status` 노출). `/health`는
  면제(리버스 프록시·오케스트레이터 헬스체크가 오탐으로 막히지 않도록).
- **데이터 읽기 인증(설계 유지, 의도적 미강제):** `/api/v1/collect/{task_id}`·`/api/v1/sync.js`
  등 읽기 채널은 `require_admin` 밖이다. 이는 실수가 아니라 **의도된 설계**다 — 이
  엔드포인트들은 자기 제출 상태 확인(클라가 방금 보낸 자기 데이터 조회)과 클라이언트
  동기화(`sync.js`가 로더의 로컬 누적 캐시를 갱신)라는 정상 사용 흐름의 일부이므로,
  일괄 `require_admin`을 걸면 그 흐름 자체가 깨진다. 대신 **엔트로피 기반 보안모델**로
  방어한다: `op_id`는 `secrets.token_hex(12)`(96bit)·`task_id`는 `uuid4()`(122bit) — 전수
  추측이 비현실적인 암호학적 난수이며 응답에 열거형 인덱스나 순번을 노출하지 않으므로
  URL을 모르면 접근할 수 없다(GA `client_id`와 동일한 "불투명 토큰 = 접근권" 모델).
  위 rate-limit이 무차별 열거(enumeration/브루트포스) 시도 자체를 늦춰 defense-in-depth를
  더한다. 더 강한 격리가 필요해지면(다중 테넌트 등) **op 바운드 인가**(요청 헤더의 op와
  조회 대상 레코드의 op_id 일치 검증)를 3차로 도입한다(선점 금지 — 실제 필요해질 때).
- ✅ **쓰기·동기화 경계(v1.4, 감사 M3·L1):** 수집 upsert 는 `(task_id, stage)` 충돌 시 **op_id 가 같을 때만**
  갱신한다(다른 op 의 덮어쓰기·소유 가로채기 금지). `sync.js` 는 `target`(요청 페이지 호스트)이 필수이고 그 사이트
  (별칭 포함) 데이터만 준다 — 로더가 응답을 그 페이지 localStorage 에 쌓으므로, 사이트 간 유출을 막는다.

## Negative (하지 말 것)
- ❌ `allow_credentials=True` + `["*"]` 동시 ❌ 실타겟 자동/대량 수집 ❌ robots 불허 무시
- ❌ 기사 본문 전문 무제한 저장/재배포 ❌ 시크릿 코드 하드코딩.
- ❌ **인증 fail-open 기본**(토큰 미설정=무인증) — 기본은 자동 생성 토큰(§5).
- ❌ **검증 없는 `sig`/HMAC 선점 필드 유지**(死코드 — 제거 또는 실구현, §6).
- ❌ ADMIN_TOKEN을 북마크릿/로더 등 클라 산출물에 임베드(`specs/17 §6`).

## Golden Test 매핑
- **GT-cors**: `tests/integration/test_cors.py` — cross-origin 응답에 ACAO는 붙되 `Access-Control-Allow-Credentials: true` 부재.
- **GT-legal(live, skip 기본)** *(미등록 — units.json·테스트 라벨 없음)*: 실타겟 수집 전 robots 확인·요청 간 ≥1s 지연 단언.
- **GT-auth-token**(`tests/integration/test_auth_token.py`): 토큰 미설정 시 자동 생성·기동 URL 노출, 무토큰 admin 호출 401,
  생성 토큰으로 200, `ARACHNE_DISABLE_AUTH=1` 시 경고+무인증.
- **GT-no-hmac**(+ 게이트 `check_no_dead_hmac`): 코드/스키마에 `HMAC_SECRET`·`sig` 부재(死코드 제거 강제).
- **GT-ratelimit**: `tests/unit/test_rate_limit.py` — 상한 초과 429+`Retry-After`, `limit<=0` 비활성,
  `/health` 면제, `op` 버킷이 IP와 독립, 무작위 `op`도 IP별 op 트래픽 버킷에 집계, 프록시 헤더는 루프백 peer에서만 신뢰.
- **GT-retention**: `tests/integration/test_retention.py` — N일 지난 레코드만 삭제·최근 레코드 보존,
  `days<=0` no-op, 검증기의 음수/파싱불가 폴백, 관리자 수동 정리 엔드포인트.
