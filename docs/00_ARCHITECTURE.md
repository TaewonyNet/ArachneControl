# 00. 아키텍처 (전체 스펙)

> 이 문서는 **단일 진실원의 최상위**. 전체 목표·비기능 요구(NFR)·컴포넌트 책임·최상위 Contract를 정의한다.
> 모듈 상세는 `specs/NN_*.md`.

---

## 1. 목표 (Goal)

사용자의 실제 브라우저 세션으로 타겟 페이지에서 데이터를 수집하되, **수집 규칙은 서버가 동적으로
발행**하고, 수집된 데이터를 **무손실로 로컬에 적재**한다. 1차 목표는 **로컬/지정 타겟에서 실데이터를
한 사이클 무손실 수집·적재·조회**(PoC를 실데이터로 검증).

**성공의 정의(한 줄):** 발행 → 브라우저 실행 → 수집 전송(2단계) → 적재(stored) → 조회 일치가
E2E 시드 시나리오(`tests/e2e`·`tests/integration`)로 자동 증명된다.

## 2. 비기능 요구 (NFR) — 내부·소규모 기준

| 항목 | 목표 | 검증 |
|---|---|---|
| **무손실(신뢰성)** | 수신한 수집은 서버 크래시·큐 유실에도 원본 보존 | write-ahead(§4.3) + E2E 시드 |
| **응답성** | 브라우저 수집 전송 응답(202) p95 < 200ms | 비동기 수신 |
| **관측성** | 레코드 상태(received→stored)·카운터를 API로 확인 가능 | `/status`, `GET /collect/{id}`에 `status` 노출 |
| **무비용** | 외부 유료 서비스 0 | SQLite·InMemoryQueue·단일 FastAPI |
| **이식성** | OS 무관·재현 | uv + `uv.lock` |
| **확장성** | 저장/큐를 인터페이스 교체만으로 Postgres/MQ 전환 | `specs/30`,`specs/40` 인터페이스 |
| **보안** | 관리 인증 **기본 ON**(Jupyter식 자동 토큰), 실타겟은 운영 게이트 | 자동 토큰 401/200, `sig`/HMAC 死코드 제거(`specs/08`) |

## 3. 컴포넌트 & 책임 분리

```
 [Browser Agent]                          [FastAPI 서버]                    [Store]
  bookmarklet(op 박힘) → loader.js?op= ──▶  Identity API ──────────▶ operators·clients(전역)
  loader: client_id(랜덤,localStorage)       Command API ── 발행
  executor(_aaq·2단계) ─HTTP(op·client·task)▶ Collection API ─ 수신(write-ahead)▶ collections(op_id 귀속)
                                           └▶ InMemoryQueue ─▶ Worker ─▶ status=stored
```
**흐름:** op 박힌 북마크릿 → loader.js?op= → client_id 확보·`/register` → `/payload` → actions/script → collect(op·client·task 동봉, 2단계).
**통합:** 어느 도메인이든 같은 op → `collections.op_id`로 한 주체. `GET /profile?op=`가 도메인 넘어 집계.

| 레이어 | 책임 | 스펙 | 비책임(하지 않음) |
|---|---|---|---|
| domain | 계약(스키마)·인터페이스 | `specs/10~40` | I/O·프레임워크 의존 |
| api | HTTP 경계·검증·디스패치 | `specs/10,20` | 비즈니스 영속화 직접 |
| adapters/store | 영속화(멱등·WAL) | `specs/30` | HTTP 인지 |
| adapters/queue | 비동기 버퍼 | `specs/40` | 영속화 |
| worker(main) | consume→stored 전이 | `specs/40` | HTTP |
| client | 인젝션·실행·전송 | `specs/50` | 서버 로직 |

> **의존 방향:** api → domain ← adapters. 역방향 금지. 확장 시 adapters만 교체.

## 4. 최상위 Contract (요약 — 상세는 specs)

### 4.1 엔드포인트 맵
| 메서드 | 경로 | 책임 | 스펙 |
|---|---|---|---|
| POST | `/agent/operators` | op 토큰 발급(설치본별 북마크릿) | `specs/15` |
| GET | `/agent/loader.js?op=` | ★실행기 번들 발행(북마크릿 진입점) | `specs/15` |
| POST | `/agent/register` | op·client 등록(전역 저장) | `specs/15` |
| GET | `/agent/profile?op=` | 주체(op) 단위 도메인 넘는 집계 | `specs/15` |
| GET | `/agent/payload?target=` | 페이로드 발행(JSON) | `specs/10` |
| GET | `/agent/payload.js?target=` | CSP 우회 발행(JS) | `specs/10` |
| PUT | `/api/v1/collect` | 수집 수신(stage별) | `specs/20` |
| GET | `/api/v1/collect.json?envelope=` | CSP 우회 수신(비콘) | `specs/20` |
| GET | `/api/v1/collect/{task_id}` | 조회(stage별, **status 포함**) | `specs/20` |
| GET | `/status` | 카운터·버전 | `specs/20` |
| GET | `/health` | 헬스 | — |

### 4.2 핵심 데이터 계약 (실 구현 일치)
- `TaskPayload`(발행) = `{task_id, target, version, script, actions[], collect_endpoint, ttl_seconds}` *(sig 제거, D-hmac-drop)*
- `CollectionEnvelope`(쓰기/수신) = `{op_id, client_id, task_id, stage("action"|"script"), target, collected_at, payload{}, client_meta{url,ua}}` *(sig 제거)* — **식별자 3종 동봉**(매개, `specs/15`): op_id=주체(도메인무관)·client_id=세션(도메인별)·task_id=사이클(중간↔최종)
- **`CollectionRecord`(읽기/조회, ★D-readmodel)** = `CollectionEnvelope` + `{status("received"|"stored"|"failed"), received_at, processed_at|null}`. 조회 API는 envelope가 아니라 **이 read model을 반환**(status 노출 — 관측성). *(orphan 필드 폐기, D-taskid)*
- `ClientProfile`(개인화) = `{client_id, is_new, seen_count, first_seen, last_seen, personalization{}}` (`specs/15`)
- **타입 규약(D4):** `task_id`=문자열(uuid4) 일관 사용. `collected_at`=ISO8601 UTC, `Z` 접미(예: `2026-05-31T00:00:00Z`). 내부 비교는 문자열로.

### 4.3 무손실 불변식 (전 모듈 공통, NFR 핵심)
1. **write-ahead:** 수신 즉시 SQLite에 `status="received"` **동기 커밋** 후 202 응답. (큐 유실과 무관하게 원본 보존)
2. **2단계 수집:** `action`→collect→`script`→collect. 멱등키 **(task_id, stage)**.
3. **상태 전이:** `received` → (worker) → `stored`. 실패 시 `failed`. 이 전이는 **조회 API로 관측 가능해야 한다**(NFR 관측성).
4. **기동 자동 복구(D-boot-recover):** 재시작/크래시로 인메모리 큐가 휘발하면 write-ahead로 DB에 남은 `received`가 정체된다. **lifespan은 워커 기동 직전 `reprocess_received()`로 정체분을 자동 `stored` 전이**시킨다 → "무손실"이 운영자 수동 개입 없이 성립. 수동 `POST /admin/reprocess`도 유지(이중 안전). 큐 포화 드롭은 `queue_dropped` 카운터로 관측(`specs/06`·`specs/40`).

### 4.4 동시성 모델 (A5)
- **단일 프로세스·단일 이벤트 루프 전제.** `uvicorn --workers >1` 금지(InMemoryQueue·싱글톤이 프로세스 로컬).
- 전역 싱글톤: `repo`/`queue`/`telemetry`(`api/deps.py`). `telemetry`는 `threading.Lock` 보호. `asyncio.Queue`는 앱 이벤트 루프에 바인딩 → **테스트도 동일 루프**에서(=lifespan 기동, `specs/07`).
- 쓰기 단일 라이터(워커) + SQLite WAL(`specs/30`).

### 4.5 공통 에러 모델 (A6)
- 모든 에러 응답 = `{"detail": <str>}`(FastAPI HTTPException 표준). 검증오류=422(FastAPI 기본 형식 허용).
- 코드 규약: 404(미등록/미존재) · 422(스키마/파싱) · 500(저장·큐 내부) · 202(수집 수락).
- 500 발생 시 `errors` 카운터 + 컨텍스트(task_id·stage) 로깅. 예외 **조용히 삼키기 금지**.

## 5. 확정 결정 (Decisions) — `.archive/docs/DEVELOPMENT_PLAN.md`의 D-1~D-20 이관·압축 + 리뷰(`01`) 추가

| ID | 결정 |
|---|---|
| D-무비용 | SQLite + InMemoryQueue + 단일 무상태 FastAPI (관리형 금지) |
| D-무손실 | write-ahead + _aaq 큐 + 2단계 collect + (task_id,stage) 멱등 |
| D-CSP | payload·collect를 js/json 확장 리소스로도 제공(connect-src 우회) |
| D-WAL | SQLite WAL + 단일 라이터(큐 소비자) |
| D-uv | 도구체인 uv 전용, `uv.lock` 재현 |
| D-게이트 | 완료 = `scripts/verify.py` exit 0 (거짓green 차단) |
| D-보안유보 | ~~1차 `sig=null` 미검증~~ → **D-auth-token·D-hmac-drop으로 대체**(토큰 기본 ON, sig 死코드 제거) |
| D-법무유보 | 로컬/지정 타겟만, 실타겟 수집은 운영 게이트 |
| D-무UI | 대시보드 UI 금지, 클라이언트는 최소 정적 |
| D-확장 | 저장/큐 인터페이스 교체로 Postgres/MQ 전환 |
| **D-auth-token** | 관리 인증 **기본 ON**(Jupyter식). 토큰 미설정 시 기동 시 자동 생성·접속 URL 로그. `ADMIN_TOKEN` 설정=안정 토큰, `ARACHNE_DISABLE_AUTH=1`=무인증(경고). fail-open 폐기 (`specs/08 §5`) |
| **D-hmac-drop** | `HMAC_SECRET`·`sig` 필드 **제거**(선언만·검증 0의 死코드). 무결성 필요 시 *실구현*으로 재도입 (`specs/08 §6`) |
| **D-pg-optional** | ✅ **(v1.2.0 구현)** 기본 SQLite **한계 명시** + 옵션 PostgreSQL(`postgres_repo.py`, `DB_URL` 스킴 분기, `arachne[postgres]` extra=asyncpg, `api/deps.py:CollectionRepo` 유니언으로 두 구현 동일 시그니처 mypy 검증, `GT-store-pg`) (`specs/30`) |
| **D-limits** | 단일프로세스·인메모리 세션/큐·SPOF·SQLite 단일노드를 **의도된 한계로 명시**(README·기동로그). 데이터는 무손실, 한계는 라이브상태 휘발+수평확장 불가 (`specs/19`) |
| D-readmodel | 읽기=`CollectionRecord`(status 포함), 쓰기=`CollectionEnvelope` 분리 (§4.2) |
| D-opid | **도메인 넘는 통합 = `op_id` 토큰**(북마크릿에 박힘, **확장 미사용**). 미등록 op는 서버 lazy 등록(거부X). op 누락 시 로더 폴백(localStorage)은 **도메인별 한계**. 진짜 통합은 op 박힌 북마크릿만. 확장은 Phase 4 (`specs/15`) |
| D-clientid | `client_id`(랜덤·localStorage·GA식, 지문 미사용) = **도메인별 세션** 매개. 통합은 op_id 담당. 셋(op·client·task)으로 중간 데이터 매개 |
| D-taskid | task_id는 1회성(수집 단위)·미영속. **orphan 개념 폐기**(재검토 #1) — 식별은 client_id가 담당 |
| D-counter | published=발행(command)·received=수신·stored=적재·errors. collect의 published 증가 제거 (`specs/06`) |
| D-cors | allow_credentials=False + origins 명시/`["*"]`. 둘 동시 금지 (`specs/08`) |
| D-test-lifespan | 통합/E2E는 lifespan 기동 필수(worker 검증) (`specs/07`) |
| D-nate-legal | 실타겟 1회 수동·robots 확인·1rps·본문 최소 (`specs/08`) |
| D-kpi | PoC 성공 = GT-1~loss+seed green + nate 픽스처 GT-real green |

| **D-commands** | **(v2)** 클라=서버 제어 **커맨드 인터프리터**(script eval → 타입 커맨드 데이터). 북마크릿 불변·서버만 갱신 (`specs/16`) |
| **D-ts-codegen** | 커맨드 단일소스=Python Pydantic → `commands.d.ts` 순수파이썬 생성. **Node는 Python 런타임에 없음**(tsc=dev/CI) |
| **D-es2017** | 클라 컴파일 타깃 **ES2017**(대상 폰 전부 지원·async 네이티브). ES5 불요 |
| **D-siteid** | merge 키 = **불투명 site_id 인덱스**(surrogate), 호스트네임은 가변 라벨. 자동매핑+수동발급. 리네임해도 데이터 불변 (`specs/16`) |
| **D-sync** | 크로스 디바이스 = **서버 허브 + 쿠키(cursor) + localStorage(array) + date-delta pull** (`specs/16`) |
| **D-actions** | **(Phase5)** 교정/수집 = **타입 액션 시퀀스(변형) → 추출** 레시피. 화이트리스트(`click/drag/scroll/hover/wait/swipe/extract/frame_extract/frame_tour`)만, `script` eval 금지(교정 경계). 단일소스 Pydantic (`specs/17`·`specs/22`) |
| **D-frame** | **(v1.1.0)** 목록→상세 이동형 사이트를 **같은 출처 iframe**으로 순회 추출(최상위 문서 불변 → 로더/세션 비단절). `frame_extract`(단일·숨김) / `frame_tour`(전면 iframe 하나로 다중 순차). cross-origin은 **클라(즉시 거부)+서버(op 최근 origin 대조 422)** 이중 방어. `extractItems`는 iframe `contentDocument`를 root로 재사용 (`specs/22`) |
| **D-calib** | 라이브 제어 파이프 = op별 인메모리 세션(폴링·명령큐·결과). **어드민 교정창 활성 시에만 폴링**. 행위 검증(DOM 변화)으로 액션 성공 확인 (`specs/17`) |
| **D-calib-schema** | ✅ **(v1.3.0)** 교정 스텝 빌더의 액션별 폼을 `ACTION_SCHEMA`(필드 정의+`toPayload`/`fromPayload`) 단일 소스로 표준화 — 구 `stepFormSpec`/`buildStep`/`stepToForm` 3분기(arg/arg2/arg3/arg4 포지셔널 필드가 액션마다 다른 의미)를 대체. 타입별 위젯(enum·tags·urllist·selector+인라인 픽)·인라인 편집·드래그 재정렬·프리셋·픽 후 `window.opener.focus()` 자동 복귀. UX 검토("클릭 이동 입력") 반영 (`specs/17`) |
| **D-recipe** | 레시피 = `site_id` 귀속, **사이트당 N개**(같은 사이트도 추출 다름). op=세션/작성자(교정 1:1) |
| **D-repo-mono** | `SqliteCollectionRepository` **단일 유지(분리 안 함)** — 내부 소규모라 분리 비용>이득. **재검토 트리거**: 다중 작성자·머지충돌·이해난이도 발생 시 |
| **D-pna** | ★ **공개 사이트엔 공개 URL 필수.** 브라우저 Private Network Access가 *공개페이지→localhost* 차단(CSP·self-signed 무관). 실측: cloudflared 공개 URL로만 실 네이트 수집 성공. self-signed https는 로컬 직접 테스트용만 |
| **D-mcp** | ✅ **(Phase6, S0+S1 서버 등록 v1.2.0)** 라이브 파이프를 **MCP 도구**로 노출(에이전트 제어 수집). **봇 회피·대량 스크래핑은 비목표**. 스코프 S0(읽기전용)→S1(단발 액션)→S2(레시피 합성, 미구현), **S3 팬아웃 금지**. 가드레일=host allowlist(기본 거부)·동시성 상한·rate-limit·op TTL을 **코드 상수+게이트로 강제**. 실제 노출은 `adapters/mcp/server.py`(mcp SDK `FastMCP`, `arachne[mcp]` opt-in extra)를 `main.py`가 `/mcp`에 마운트 — `ENABLE_MCP`(기본 OFF) 요청시점 동적 게이트(D-mcp-fresh-lifespan 참조) (`specs/18`) |

### 5.1 하드닝 결정 (전수 리뷰 P0~P2 반영 — secure-by-default·무손실 자동화)

| ID | 결정 |
|---|---|
| **D-boot-recover** | 기동 시 `reprocess_received()` 자동 실행 → `received` 정체분 무손실 자동 복구(§4.3-4). 큐 드롭은 `queue_dropped` 카운터 관측 (`specs/30`·`specs/40`·`specs/06`) |
| **D-auth-uifree** | 관리 인증 면제는 `require_admin` 내부 화이트리스트(`_AUTH_EXEMPT_PATHS={"/ui"}`)로 **정식 처리**. 구 import-시점 monkeypatch(`_patch_auth`) **폐기** — 보안 정합성이 임포트 순서에 의존하지 않는다 (`specs/08 §5`) |
| **D-token-priority** | `effective_admin_token()` 우선순위 단일화: ADMIN_TOKEN(명시) > DISABLE_AUTH(무인증) > 자동생성. ADMIN_TOKEN이 DISABLE_AUTH보다 **우선**(fail-secure). 토큰 비교 timing-safe(`compare_digest`). 토큰은 **콘솔 전용**(LOG_BUFFER/`/admin/logs` 미노출) (`specs/08 §5`) |
| **D-script-optin** | 클라 `script` 커맨드(`new Function` eval, RCE 표면)는 **기본 비활성**. 로더 `src`에 `?allowScript=1` 명시(운영자 opt-in) 시에만 실행. 미허용 시 드롭+`console.warn` (`specs/16`·`specs/50`) |
| **D-beacon-origin** | 클라 `beacon` 송출 대상(`to`)을 **서버 오리진으로 제한**(임의 외부 exfil 차단). 타 오리진은 드롭+경고 (`specs/16`) |
| **D-op-sanitize** | `GET /agent/loader.js?op=`의 `op`를 화이트리스트 정규화(`^op_[a-f0-9]+$`, 미일치 시 `unknown`) — JS 본문 보간 전 반사형 인젝션 차단 (`specs/15`) |
| **D-mcp-revalidate** | MCP `run_recipe`는 발행 시점에 각 step을 `parse_action`으로 **재검증**(저장 검증 단일 방어선 비의존)+`MCP_MAX_SEQUENCE_LEN` 상한, 전 step 통과 후에만 원자 발행. `action`/`run_recipe`는 정규화 모델(`model_dump()`) 발행(extra 밀반입 차단). `connect(op, host)` 바인딩 시 `action`도 host allowlist 강제. `connect(op, repo=repo)`는 host 생략 시 `repo.last_client_url(op)`에서 자동 유도(D-mcp-auto-host). `_Holder`는 TTL 만료 좀비 슬롯 자동 sweep(동시성 상한 오염 방지) (`specs/18`) |
| **D-sqlite-busy** | SQLite 연결에 `PRAGMA busy_timeout=5000` — collect 직접쓰기+워커쓰기 동시 라이터 현실에서 락 경합 시 즉시 실패(SQLITE_BUSY) 대신 대기·재시도. `journal_mode=WAL`은 init 1회 (`specs/30`) |
| **D-worker-safe-cancel** | ✅ **(v1.2.1, 세그폴트 근본수정)** 워커가 DB 작업 중(`run_in_executor` 스레드 in-flight)일 때 `Task.cancel()`하면, 멈추지 않은 스레드가 여전히 커넥션을 쓰는 도중 `finally: conn.close()`가 동시 실행돼 C레벨 레이스로 세그폴트(`asyncio.shield()`도 `Runner.close()`의 `_cancel_all_tasks()`를 못 막아 무력). lifespan shutdown이 워커의 `asyncio.Event`(작업 중 clear·유휴 시 set)를 먼저 기다린 뒤에만 cancel() — 안전한 지점(큐 대기)에서만 취소 (`specs/40`) |
| **D-collected-utc** | `collected_at`이 naive로 들어오면 UTC-aware로 정규화(오프셋 일관, `Z`≡`+00:00`). 이미 tz-aware면 무가공 (`specs/20`·§4.2) |
| **D-flag-normalize** | bool 플래그(`DISABLE_AUTH`·`DISABLE_TUNNEL`) 빈 문자열/None을 `False`로 정규화 — `.env`의 `ARACHNE_DISABLE_AUTH=`(값 없음)가 기동 크래시로 번지지 않도록 (`specs/05`) |
| **D-client-crypto** | v2 로더 난수(client_id·task_id·JSONP 콜백명)는 `crypto.getRandomValues` 우선(미지원 폴백). 중복 주입 시 네트워크 부작용(자가 commands.js·폴링) 1회 가드 (`specs/50`) |
| **D-tunnel-optin** | cloudflared quick tunnel은 **명시 opt-in**(`ENABLE_TUNNEL=1`, 기본 OFF=로컬 전용). 목적=임시 HTTPS·테스트. 우선순위 `PUBLIC_URL`(정적) > `ENABLE_TUNNEL`(임시) > disabled. `DISABLE_TUNNEL`은 kill-switch. **정상 서비스는 고정 HTTPS 인증서·인바운드 필요**(quick tunnel은 재시작마다 URL 변경) — 기동 시 경고 (`specs/21`·`specs/05`) |
| **D-ratelimit** | **(v1.2.0)** `RateLimitMiddleware`가 전 엔드포인트에 고정 윈도(60s) 상한(기본 600/분) 강제. 키 우선순위 `op` 쿼리파라미터 > client IP(터널 뒤 IP 수렴 대비). 초과 시 429+`Retry-After`, `rate_limited` 카운터 (`specs/08 §7`) |
| **D-retention** | **(v1.2.0)** `RETENTION_DAYS`(기본 `0`=무제한 보존, 자동삭제는 명시 opt-in). `N>0`이면 `received_at` 기준 `N`일 지난 `collections`을 기동 즉시+매일 자동 정리. 음수/파싱불가는 검증기가 `0`으로 안전 폴백. 수동 트리거 `POST /admin/retention/purge` (`specs/08 §3`) |
| **D-metrics** | **(v1.2.0)** `GET /metrics`(공개)가 `TelemetryTracker` 카운터를 Prometheus 텍스트 노출 형식으로 재노출. 새 의존성 없이 직접 구성(카운터 6종+build_info만이라 과설계 불필요) (`specs/06`) |

> 신설 스펙: `specs/05_config` · `06_observability` · `07_testing` · `08_security_legal` · `15_identity` · **`16_commands`(v2 커맨드)** · **`17_live_calibration`(액션 레시피 교정)** · **`18_mcp_agent_control`(에이전트 제어, Phase6)** · **`19_deployment_scaling`(운영 한계·확장 로드맵)** · **`21_tunnel`(공개 URL 터널)** · **`22_frame_extract`(iframe 페이지 제어 추출, v1.1.0)**.

## 6. 이음새 부채 (해소 완료 — 이력)
> 아래 4종은 본 스펙이 요구하던 to-be이며 **모두 해소됐다**(게이트로 상시 보증).
- ✅ 조회 API `status` 노출 — `CollectionRecord` read model(`specs/30`).
- ✅ lifespan 기동 worker→stored 검증 — D-test-lifespan(`specs/07`), `80_E2E`.
- ✅ `/status` 버전 `VERSION` 파일 참조(`specs/06`).
- ✅ `adapters/__init__.py` — mypy 0건.

## 6.1 잔존 설계 항목 (현 안전, 후속)
> 현 구현은 안전하나 구조적 강화는 후속 과제. 회귀 방지 권고.
- ✅ **MCP `action` host 자동 강제(D-mcp-auto-host, v1.2.0):** `connect(op, repo=repo)`로 host를 생략해도 op의 최근 `client_meta.url`(`repo.last_client_url`)에서 hostname을 자동 유도해 바인딩한다. 호출자가 host를 깜빡해도 allowlist가 무방비로 뚫리지 않는다(`specs/18`). host를 명시하면 그 값이 우선. repo도 host도 없으면 미바인딩(하위호환, S1 기본 계약만 적용). MCP 서버 등록(아래 D-mcp-fresh-lifespan)의 `connect` 도구 래퍼가 이 자동유도를 실제로 사용한다.
- ✅ **MCP 세션 매니저 lifespan 재생성(D-mcp-fresh-lifespan, v1.2.0):** mcp SDK의 `StreamableHTTPSessionManager.run()`은 인스턴스당 평생 1회만 호출 가능 — `app`이 프로세스 내 모듈 싱글톤이라 lifespan이 여러 번(재시작·테스트) 돌 수 있으므로 `FastMCP` 서버는 **lifespan 기동마다 새로 생성**하고 `main.py:_MCP_STATE` dict로 "지금 살아있는" 인스턴스를 게이트(`_MCPGateMiddleware`)가 매 요청 조회한다. 모듈 싱글톤으로 뒀다가 두 번째 기동에서 `RuntimeError`로 죽는 것을 실측 후 수정(`specs/18 §2.1`).
- ✅ **Rate-limit(v1.2.0, D-ratelimit):** `RateLimitMiddleware`가 전 엔드포인트에 고정 윈도(60s)
  상한을 강제(기본 600/분, `op` 쿼리파라미터 우선 키 — 터널 뒤 IP 수렴 대비). `429`+`Retry-After`,
  `rate_limited` 카운터(`/status`) (`specs/08 §7`).
- **읽기 인증(설계 유지):** 개방 비콘(`/api/v1/*.json`·`sync.js`)은 자기 제출 확인·클라 동기화라는
  정상 흐름이라 `require_admin`을 걸지 않고, op_id(96bit)·task_id(122bit) 엔트로피 + 위 rate-limit로
  방어한다(의도된 설계, `specs/08 §7`). 더 강한 격리가 필요해지면 op 바운드 인가를 3차로.
- ✅ **게이트 정밀화(v1.2.0, `scripts/verify.py`):** `check_endpoint_auth`가 이제 **GET도 스캔**(admin 전용 GET에서 `require_admin`이 실수로 빠져도 적발 — 공개 GET 채널은 `public_routes`에 명시 화이트리스트, `specs/08 §7`). `_is_pytest_raises_call`이 `pytest.raises`/`raises`만 정확 매칭(이름에 우연히 "raises"가 들어간 무관 컨텍스트매니저 오판정 제거). 신설 `check_no_asgitransport_stored_fakegreen`이 lifespan 미기동(`TestClient`/`LifespanManager` 없이 `ASGITransport`만 사용) 상태에서 `status == "stored"` 등가단언을 정적으로 적발(D1 함정, `specs/07`).
