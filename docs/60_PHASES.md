# 60. Phase 구현 플랜 (체크리스트)

> 범위: **내부·소규모, PoC를 실데이터로 탄탄히.** 각 Phase 완료 = `uv run python scripts/verify.py` 관련부 green.
> 버전 규약: 스펙 확정=PATCH, 구현+게이트 green=MINOR, MAJOR=사람만. 승격 시 게이트 출력 첨부.

---

## Phase 0 — 게이트 green 정상화 + P0 정합 `[현 최우선]`
> 현 코드는 런타임 동작하나 게이트 FAIL(6) + 리뷰(`01`) P0 빈틈. 거짓 승격(VERSION 0.1.0)을 진짜로 만든다.
- [ ] **(D5)** `adapters/__init__.py` 등 누락 패키지 `__init__.py` 추가 → mypy green
- [ ] **(A1/D2)** `CollectionRecord` read model 신설 + `repo.get`이 status 반환 + `GET /collect/{id}`에 status 노출 (`specs/20`,`30`)
- [ ] **(A4/D6)** 카운터 의미 교정: collect의 `published` 증가 제거, command에서 `published` (`specs/06`)
- [ ] **(D2)** `/status` 버전 `VERSION` 파일 참조(하드코딩 제거)
- [ ] **(A3)** config 검증 보강: 손상 TARGETS 경고 로깅 (`specs/05`)
- [ ] **(D1)** 통합테스트 lifespan 기동으로 교정 + **GT-seed**(worker→stored) 추가 (`specs/07`,`80_E2E`)
- [ ] 테스트에 GT-id 라벨(`GT-1·2·3·loss·seed`) 명시 → 추적성 green
- [ ] `uv run python scripts/verify.py` **exit 0** → progress에 출력 첨부 후 VERSION 확정
- **DoD:** 게이트 green + 위 P0 전부. (참조: `docs/01_REVIEW_PRIORITIES.md` P0)

## Phase 1 — PoC 무손실 단일 사이클 + 식별 `[핵심]`
> 모듈 대부분 구현됨. 완료조건 = 부품 GT + **이음새 GT(seed)** + 식별/로더.
- [ ] GT-1(발행)·GT-2(수신·멱등)·GT-3(2단계 일치)·GT-loss(무손실) green
- [ ] **신규(`specs/15`)**: `POST /agent/operators`·`GET /agent/loader.js?op=`(#2)·`POST /agent/register`(lazy)·`GET /agent/profile?op=` + `operators`·`clients` 테이블 + `install.html` 서빙
- [ ] **스키마 변경(P0)**: `CollectionEnvelope`에 `op_id`·`client_id` 필드 추가(현 schemas.py 없음)
- [ ] **GT-loader**·**GT-register**·**GT-correlate**(두 도메인 같은 op → profile 한 주체 집계) green
- [ ] collect 봉투에 `op_id`·`client_id`·`task_id` 동봉·op_id 귀속 적재
- [ ] **GT-seed**(`docs/80`): lifespan ON 시드 사이클로 `received→stored` 전이·`/status.stored` 증가 단언 ← *이음새 봉쇄*
- **DoD:** verify.py green(부품+seed+식별). MINOR 승격.

## Phase 2 — 실데이터 획득 E2E `[당신이 경험하려는 것]`
> 더미가 아니라 **실 형태 데이터**로 한 사이클을 브라우저로 자동 검증.
- [ ] pytest 서버 부트스트랩(데몬 스레드 + 테스트 DB, **lifespan 포함**)
- [ ] 실데이터 픽스처: 실제 페이지를 캡처한 HTML을 로컬 서빙(`docs/80` — 실타겟 여부는 운영 게이트)
- [x] Playwright: 북마크릿(loader) 주입→payload 수신(200)→DOM 파싱→collect(202)→적재
- [x] **GT-E2E**: 단계별 단위 테스트(`tests/e2e/test_e2e_cycle.py`) 6단계 + `status=="stored"` 단언 (CI green)
- [ ] **GT-real(라이브)**: 실 m.nate.com — Scrapling+`@pytest.mark.live`(게이트 skip, 승인 트리거). `docs/80` SCENARIO-5 구현 계약
- [ ] **GT 라벨 정본화**: GT-1/GT-3 등을 정본 테스트로 이동(`specs/07` 매핑)
- [ ] **버전·기록(C)**: 게이트 green → `VERSION` MINOR 승격(Phase2 = `0.2.0`) + 커밋 메시지에 verify 출력 요약
- **DoD:** `uv run python scripts/verify.py` exit 0(라이브 제외) + 위 항목.

## Phase 3 — Production 검증 (내부 기준) `[배포 전]`
- [x] CI: `uv run python scripts/verify.py` 단일 명령 = 게이트(green)
- [x] 기본 보안: **CORS credentials=False(D-cors) + GT-cors 가드** · 입력검증(Pydantic) · 로그 마스킹(`specs/06`)
- [x] 관측성: `/status`·구조적 로깅(`specs/06`)
- [–] 성능 p95<200ms: **의도적 descope** — 인프로세스 측정은 자명통과(얕은 테스트, 교훈#3). 실부하 테스트는 내부 PoC 범위 밖. 필요 시 별도.
- **DoD:** `uv run python scripts/verify.py` exit 0 + 보안/관측성 항목 green. ✅

## Phase 4 — v2 커맨드 런타임 `[완료 ✅ · VERSION 0.3.0]`
> 클라 = script eval(v1) → **서버 제어 커맨드 인터프리터(v2)**. 계약 = `specs/16_commands.md`(락됨).
> 환경 관문 실증 완료: bun build·TS→ES2017·loader.v2.js 서빙·실브라우저 E2E 전부 green.

- [x] **v2-A** 커맨드 계약: Pydantic 커맨드 union(`collect`·`beacon`·`on-click`·`define-button`·`sync`·`set`·`script`) + `gen_dts()`(순수파이썬 → `commands.d.ts`) + 발행 검증. → **GT-cmd·GT-dts**
- [x] **v2-B** TS 인터프리터(`client/ts/loader.ts`): 핸들러 레지스트리 → `bun build`로 ES2017 `loader.v2.js`(dev/CI, 체크인) → 서버 정적 서빙(`GET /agent/loader.v2.js`). 서버 커맨드 발행(`GET /agent/commands.js`, parse_command 검증). 실브라우저 E2E(loader 주입→자가구동 collect→비콘→DB stored). → **GT-interp·GT-build·GT-E2E-v2**
- [x] **v2-C** site_id 매핑(`sites`/`site_hosts` 자동+수동, 불투명 인덱스·라벨변경 불변) + 동기화(JSONP date-delta pull·localStorage site_id array 누적·cursor). → **GT-siteid·GT-sync**
- **DoD:** ✅ `uv run python scripts/verify.py` exit 0(54 passed, assert 197, mypy·ruff 클린). v1(Phase 0~3) 회귀 없음. VERSION 0.3.0.

## Phase 5 — 라이브 교정 · 액션 레시피 `[완료 ✅ · VERSION 0.4.0]`
> 맹목 등록 → **서버가 액션(click·scroll·swipe…)으로 페이지를 변형시킨 뒤 목록 추출**하는
> 레시피를 어드민에서 제어·검증·저장. 계약 = `specs/17_live_calibration.md`.

- [x] **D1a** 타입 액션 union(`actions.py`, 화이트리스트·`script` 금지) + `recipes` 테이블(site_id 귀속·사이트당 N) + 라이브 파이프 타입화 + 교정 중에만 폴링. → **GT-action·GT-recipe**
- [x] **D1b** loader 액션 실행 + 행위 검증(found·dom_delta·scroll_delta…) + stop 처리. → **GT-action(실브라우저)**
- [x] **D2** 교정 콘솔 UI(액션 타임라인·단계 테스트·전체 재생·추출 미리보기·레시피 저장).
- [x] **WebUI** 6탭(현황·북마크릿·교정·사이트·데이터·로그) + 옵트인 `ADMIN_TOKEN` 인증. → **GT-admin**
- [x] **실 공개 사이트**: self-signed https(`gen_cert`)·`swipe`·**PNA 발견 → cloudflared 공개URL 필수**. 실 m.news.nate.com 수집 실증(47건). 자동화 `pytest -m live`. → **GT-https·GT-tunnel·(live)GT-real-tunnel**
- [x] **테스트 피라미드**: 순수 로직 단위테스트(Python `parse_action` + JS `genSelector`/`parseScriptSrc` via `bun test`) 게이트화.
- **DoD:** ✅ `uv run python scripts/verify.py` exit 0(pytest·ruff·mypy·bun test). v1~v2 회귀 없음. VERSION 0.4.0.

## Phase 6 — Scale-up / Agent Tool `[FUTURE]`
- Postgres·RabbitMQ·Celery·DLQ(인터페이스 교체). 보안(서명)·법무 게이트 해소 선행. 기록 모드(제스처 자동 단계화)·레시피 스케줄 수집.
- **공개 URL 자동 확보 (`specs/21`)**: 기동 시 cloudflared try-tunnel 자동 시도(기본 ON). 사용자 지정 도메인(`PUBLIC_URL`) 설정 시 터널 미시작. `DISABLE_TUNNEL=true`로 로컬 전용 억제 가능. BASE_URL을 `/status`·WebUI·북마크릿에 전파. GT-tunnel-extract·GT-public-url-config·GT-disable-tunnel.
- **MCP 에이전트 제어형 도구화 (`specs/18`, `D-mcp`)**: 라이브 파이프를 MCP 도구로 노출. **봇 회피·대량 스크래핑 비목표.** 스코프 S0(읽기전용)→S1(단발 액션)→S2(레시피 합성), **S3 팬아웃 금지.** 가드레일(host allowlist·동시성 상한·rate-limit·op TTL)을 코드 상수+게이트로 강제. **진행 순서: S0 구현+게이트 green → S1.** (S0 구현·라이브 파이프 실네이트 E2E 완료.)
- **다계정 개인화 비교 E2E (`specs/18` §8.3)**: 본인 계정 여러 개(실세션)로 같은 recipe 실행 → 계정별 결과 diff(YouTube 추천/검색 개인화 관측). 소수·저동시(≠S3), 로그인은 사람·수동, ToS·rate-limit 준수, 수집 최소화. 로그인 우회는 자동 E2E 불가(수동 영역, §8.1~8.2).

---

### 의존성·순서 (스킵 금지 — `scripts/units.json`)
```
Phase0(게이트) → Phase1(seed) → Phase2(E2E) → Phase3(Prod) → Phase4(v2) → Phase5(교정·레시피) → Phase6(future)
```
critical-path = Phase 0·1. 막히면 BLOCKER(스킵 금지).
