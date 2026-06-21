# 01. 스펙 정밀 리뷰 & 우선순위 (3관점 게이트)

> 목적: **누락 0**으로 스펙을 세분화한다. 아키텍처(1차)→개발자(2차)→사업(3차) 순으로
> 빈틈을 스캔하고, 우선순위(P0~P2)를 매긴 뒤 각 항목을 책임 스펙 문서로 이관·상세화한다.
> 결정은 `00_ARCHITECTURE §5`에 D-id로 확정. 이 문서는 *무엇이 빠졌고 어디서 메우는지*의 색인.

---

## 1차 — 🏛 아키텍처 관점 (구조·경계·불변식)

| # | 발견된 빈틈 | 영향 | 해소 위치 |
|---|---|---|---|
| A1 | **읽기/쓰기 모델 미분리** — 조회가 `CollectionEnvelope`(status 없음)를 반환 → 관측성 NFR 위반 | 🔴 | `specs/20`, `specs/30`: `CollectionRecord`(read model) 신설 |
| A2 | ~~task_id 고아~~ → **✅ 해결**: orphan 폐기, **`op_id` 토큰 식별 도입**(`specs/15`, 북마크릿 운반·도메인 통합). client_id=세션 보조 | ✅ | `specs/15` 신설 |
| #2 | **loader.js 서빙 라우트 없음** → 브라우저 수집 시작 불가 | 🔴 → **✅** | `specs/15` `GET /agent/loader.js` + 정적 서빙 |
| A3 | **설정(config) 계약 산재** — DB_URL/TARGETS/CORS/HMAC 로딩 규칙 미문서화 | 🟡 | `specs/05_config.md` 신설 |
| A4 | **관측성 모듈 미정의** — 카운터 의미(published 언제 증가)·로깅 규약 흩어짐 | 🟡 | `specs/06_observability.md` 신설 |
| A5 | **동시성 모델 불명** — 전역 싱글톤(repo/queue/telemetry)·asyncio.Queue 루프 바인딩·다중워커 금지 | 🟡 | `00_ARCH §4.4`(신설), `specs/40` |
| A6 | **에러 응답 모델 비표준** — 모듈마다 detail 형식 제각각 | 🟢 | `00_ARCH §4.5`(신설) 공통 에러 모델 |
| A7 | **생명주기 소유권** — DB 스키마 init/마이그레이션·워커 기동/종료 책임 | 🟢 | `specs/40`, `specs/05` |
| A8 | **CORS 모순** — `allow_credentials=True` + `origins=["*"]`는 브라우저가 거부 | 🟡 | `specs/08_security_legal.md` |

## 2차 — 👷 개발자 관점 (구현 가능성·테스트)

| # | 발견된 빈틈 | 영향 | 해소 위치 |
|---|---|---|---|
| D1 | **테스트 하네스 미스펙** — 통합테스트가 lifespan 미기동 → worker 미검증(가짜green) | 🔴 | `specs/07_testing.md` 신설 |
| D2 | **status 노출에 모델 변경 필요** — 조회 시 read model·repo.get 반환형 확정 | 🔴 | `specs/20`,`specs/30` |
| D3 | **함수 시그니처 미고정** — db.init_db / get_db_session_ctx / repo 반환 타입 | 🟡 | `specs/30`,`specs/05` |
| D4 | **datetime/타입 규약** — collected_at "Z" 포맷·task_id UUID\|str 혼용 | 🟡 | `specs/20`, `00_ARCH §4.2` |
| D5 | **패키징** — `adapters/__init__.py` 누락 → mypy FAIL | 🔴 | `60_PHASES` Phase 0 |
| D6 | **published 카운터 의미 오류** — collect에서 증가(발행 아님) | 🟡 | `specs/06` |
| D7 | **비콘 한계** — collect.json GET URL 길이·인코딩 에러 처리 | 🟢 | `specs/20` |
| D8 | **swipe 액션 구현 상세** — 픽스처(scroll 등가) vs 실브라우저(터치) | 🟡 | `specs/50`,`specs/07` |

## 3차 — 💼 사업 관점 (가치·리스크·운영)

| # | 발견된 빈틈 | 영향 | 해소 위치 |
|---|---|---|---|
| B1 | **실타겟(m.nate) 법적/ToS 가드 없음** — robots·rate-limit·저작권 본문 | 🔴 | `specs/08_security_legal.md` |
| B2 | **성공 지표(KPI) 미정의** — "주말 PoC 성공"의 측정 기준 | 🟡 | `00_ARCH §2`(NFR 보강), 본 문서 §5 |
| B3 | **운영 Runbook 부재** — 기동·모니터·실패 시 대응 | 🟡 | `specs/06` + README |
| B4 | **데이터 보존·개인정보** — 수집 데이터 보존기한·PII | 🟢 | `specs/08` |
| B5 | **범위 스코프 가드** — PoC에서 명시적 제외 목록 | 🟡 | `00_ARCH` |

---

## 우선순위 매트릭스 (목적 = 주말 내 실데이터 PoC 무손실 완주)

### P0 — 지금 (Phase 0~1 정확성·게이트·이음새 차단)
- A1/D2 읽기모델(status) · D1 테스트 하네스(lifespan) · D5 패키징 · A4/D6 카운터 의미 · A3 config 스펙 · A6 에러모델
- → 이게 없으면 "합쳐짐"을 증명 못 하고 게이트가 거짓 통과 위험.

### P1 — 다음 (Phase 2 실데이터 nate)
- B1 nate 법적 가드 · D8 swipe · A2 task_id 정책 · A8 CORS · D4 타입규약 · D7 비콘 · B2 KPI · B3 Runbook

### P2 — 이후 (확장·하드닝)
- A5 다중워커/스케일 · B4 보존/PII · 보안 서명(sig) · A7 마이그레이션

---

## 확정 결정 (이번 리뷰에서 — `00_ARCHITECTURE §5`에 D-id로 등록)
| D-id | 결정 |
|---|---|
| D-readmodel | 쓰기=`CollectionEnvelope`, 읽기=`CollectionRecord`(envelope+status+received_at+processed_at). 조회 API는 read model 반환(status 포함) |
| D-opid/taskid | **orphan 폐기.** 주체 식별=`op_id`(북마크릿 운반·도메인 통합·lazy 등록), task_id는 1회성. 상세는 `00 §5`·`specs/15` |
| D-counter | `published`=발행(command), `received`=수신(collect), `stored`=적재(worker), `errors`. collect의 published 증가 제거 |
| D-cors | `allow_credentials=False` + `allow_origins`=명시 목록 또는 `["*"]`(쿠키 미사용이므로). 둘 동시 금지 |
| D-test-lifespan | 통합/E2E는 `LifespanManager`/`TestClient` 컨텍스트로 **lifespan 기동 필수**(worker 검증) |
| D-nate-legal | 실타겟 1회 **수동 트리거**·`robots.txt` 확인·**1 req/sec**·본문은 옵션/길이제한. ToS 책임 운영자 |
| D-kpi | PoC 성공 = GT-1~loss+seed green **AND** nate 픽스처 GT-real green(ranking≥10 추출·status=stored) |

> 위 결정의 상세 계약은 각 책임 스펙(아래 신설/보강)에 전개한다.
