# 19. Deployment & Scaling — 운영 한계 명시 · 확장 로드맵

**책임:** 현 아키텍처의 **운영 한계를 명시적 계약으로 고정**하고, 서비스화 시 한계를 푸는
경로(외부화 로드맵)를 정의한다. "어디까지가 설계 의도된 한계인가"를 사용자·운영자에게
거짓 기대 없이 전달하는 것이 목적이다.
**해소:** 전수 리뷰(아키텍트+서비스엔지니어) P0/P2.

---

## 1. 운영 한계 (Limitations — 의도된 경계, ★ D-limits)

> 본 시스템의 1차 목표는 **내부·소규모 단일 노드** 수집이다. 아래는 결함이 아니라
> **설계상 수용된 한계**이며, 푸는 방법은 §2 로드맵에 있다. README·`/status`·기동 로그로 노출한다.

| 한계 | 근거(코드) | 영향 | 회피 |
|---|---|---|---|
| **단일 프로세스·단일 루프** | `00 §4.4`, `uvicorn --workers 1` | 수평 확장 불가, 1 레플리카 | §2 외부화 |
| **인메모리 라이브 세션** | `SESSIONS`(`session_registry.py`) | 재시작 시 **교정 파이프 상태 소실**(수집 데이터는 무손실 보존) | §2 Redis |
| **인메모리 인제스트 큐** | `InMemoryQueue`(`memory_queue.py`) | 재시작 시 인플라이트 큐 소실 → `reprocess_received()`로 복구 | §2 durable MQ |
| **SPOF** | 단일 워커 | 프로세스 다운 = 전 서비스 다운 | §2 + 오케스트레이터 재기동 |
| **SQLite 단일 노드**(기본) | `specs/30` | 다중 호스트 공유 불가, 쓰기 직렬화 | ✅ `specs/30` 옵션 PostgreSQL(v1.2.0, `arachne[postgres]`) — 이미 사용 가능 |

**불변식(한계 하에서도 보장):** 수신된 수집은 §00 §4.3 write-ahead로 **무손실**. 한계는
"라이브 제어 상태의 휘발성"과 "수평 확장 불가"이지 **데이터 유실이 아니다**.

## 2. 확장 로드맵 (한계 해소 — 인터페이스 교체)

> 기존 의존 방향(`api → domain ← adapters`)을 유지한 채 **adapters만 교체**한다(`D-확장`).

| 외부화 대상 | to-be | 교체 지점 | 트리거 |
|---|---|---|---|
| 라이브 세션 | **Redis**(op별 상태 + pub/sub 명령 전달) | `SessionRegistry` 인터페이스화 | 레플리카 ≥2 필요 시 |
| 인제스트 큐 | **durable MQ**(Redis Stream/RabbitMQ) | `IIngestQueue` | 처리량·내구성 요구 시 |
| ✅ 스토어 | **PostgreSQL**(v1.2.0 구현됨 — TEXT 컬럼, JSONB 아님. 이유는 `specs/30` §설계 결정 참조) | `ICollectionRepository`(`specs/30`) | 다중 노드·쓰기 볼륨 시 opt-in |

- 외부화 전까지는 **§1 한계를 README·기동 로그에 명시**해 기대치를 정렬한다.
- 세션/큐를 외부화하면 `00 §4.4`의 `--workers 1` 제약이 풀린다(그 전까지 강제 유지).

## 3. 그레이스풀 드레인 (종료 시 churn 감소)

- ✅ **(v1.2.1, D-worker-safe-cancel)** lifespan 종료는 더 이상 워커를 무조건 즉시 cancel하지
  않는다 — 워커가 DB 작업 중(`run_in_executor` in-flight)이면 `asyncio.Event`로 감지해
  **안전한 지점(큐 대기 중)으로 돌아올 때까지 최대 5s 대기한 뒤에만** cancel한다. 이는 원래
  단순 "재처리 감소"가 목적이었던 이 절의 to-be보다 더 근본적인 이유(취소-DB작업 경합
  세그폴트 재현·확인 후 수정)로 먼저 구현됐다 — `specs/40` 참조.
- 남은 to-be(운영 품질, 필수 아님): 종료 신호 시 **publish 자체를 먼저 중단**해 신규 인입을
  막은 뒤 드레인하는 것 — 현재는 in-flight 1건만 안전하게 기다리고, 큐에 쌓인 나머지는
  여전히 reprocess로 복구(데이터 정합성은 이미 보장되므로 유실은 아님).

## 4. 스키마 마이그레이션 (현 try/except → 버전드)

- 현재 `db.py`는 `try/except: ALTER TABLE ADD COLUMN`(가산만·무음 실패)으로 진화. **소규모 1차엔 충분**하나
  rename/drop/백필 불가, 실패가 조용함.
- to-be: **alembic**(또는 경량 버전드 러너) 도입 — `schema_version` 테이블 + 순차 up 마이그레이션.
  SQLite/Postgres 공통 경로.

## 5. 버전 단일화 (드리프트 제거)

- `/status`·`/metrics`·FastAPI `version`은 **`VERSION` 파일을 읽어** 노출(하드코딩 금지). `arachne/__init__.py:_detect_version()`(→ `__version__`, `specs/06`)
  단일 헬퍼(설치본은 패키지 메타데이터로 폴백). `pyproject` version도 `VERSION`과 정합(단일 진실원 = `VERSION` 파일, 값 자체는
  릴리스마다 바뀌므로 여기 하드코딩하지 않는다 — 현재값은 루트 `VERSION` 파일 참조).

## 6. 공개 URL 접근 한계

- **PNA(Private Network Access) 제약:** 브라우저는 공개 페이지(https)에서 로컬호스트(http)로의 서브리소스 로드를 차단한다.
  실 공개 사이트 수집 시 **공개 URL이 필수**다. 터널은 **기본 OFF** — `PUBLIC_URL`(고정 도메인, 권장) 또는 `ENABLE_TUNNEL=1`(cloudflared 임시 quick tunnel, opt-in).
- **try-tunnel URL은 재시작마다 변경**: 고정 URL이 필요한 경우 `PUBLIC_URL` 환경변수로 사용자 지정 도메인을 설정한다.
- 상세 계약: `specs/21_tunnel.md`.

## Negative
- ❌ 한계를 숨기고 "프로덕션 서비스"로 표기 ❌ 세션/큐 외부화 전 `--workers >1`
- ❌ 마이그레이션을 파괴적 수동 SQL로 운영 DB에 직접 적용
- ❌ 공개 사이트 수집 시 cloudflared/`PUBLIC_URL` 없이 localhost URL로 북마크릿 배포 (PNA 차단).

## Golden Test 매핑
- **GT-version**(향후, 미등록): `FastAPI().version == VERSION 파일`(드리프트 차단).
- **GT-limits-doc**(향후, 미등록): README/`/status`에 단일노드 한계 문구·`workers` 경고 노출.
