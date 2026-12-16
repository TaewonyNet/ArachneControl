# 30. Store — 영속화 어댑터 (SQLite)

**책임:** 수집 봉투를 멱등·무손실로 적재하고 stage별 조회·통계를 제공한다.
**모듈:** `src/arachne/adapters/store/{db.py, sqlite_repo.py, postgres_repo.py}` · 인터페이스 `domain/interfaces.py:ICollectionRepository`(핵심 3메서드만 — 나머지 메서드는 두 구현이 같은 시그니처로 제공, `api/deps.py:CollectionRepo` 유니언으로 mypy 검증)

---

## 인터페이스 Contract
```python
class ICollectionRepository(ABC):
    async def upsert(self, envelope: CollectionEnvelope, status: str = "stored") -> None: ...
    async def get(self, task_id: UUID | str, stage: str | None = None) -> list[CollectionRecord]: ...   # ★ read model(status 포함)
    async def stats(self) -> dict[str, Any]: ...
```
- ★ `get`은 **`CollectionRecord`**(envelope + `status`·`received_at`·`processed_at`)를 반환한다(`00_ARCHITECTURE §4.2`, D-readmodel). 조회 API의 status 노출 근거. `orphan` 필드는 폐기됐다(D-taskid — task_id는 1회성·미영속, orphan 판정 없음).
- `upsert`는 `status="stored"`일 때만 `processed_at`을 현재 시각으로 기록하고, `received`(write-ahead)면 NULL 로 둔다. `received_at`은 최초 INSERT 값 유지.
- **충돌 갱신은 같은 op만(v1.4, 감사 M3):** `ON CONFLICT(task_id, stage) DO UPDATE … WHERE collections.op_id IS excluded.op_id`(PG: `IS NOT DISTINCT FROM`) — 다른 op의 제출은 조용히 무시(덮어쓰기·소유 가로채기 금지, `specs/08 §7`).
- `site_id`는 upsert 시 `target` 호스트로 자동 해석(`_resolve_site_sync`, `specs/16 §5`).

## 스키마 (collections)
| 컬럼 | 타입 | 비고 |
|---|---|---|
| id | INTEGER PK | |
| op_id | TEXT | ★ 주체 귀속(도메인무관, `specs/15`) |
| client_id | TEXT | 도메인별 세션 |
| task_id | TEXT | 사이클(action↔script 매개) |
| stage | TEXT | "action"\|"script" |
| target | TEXT | |
| site_id | TEXT | 불투명 사이트 인덱스(`specs/16 §5`) — 마이그레이션 추가 컬럼 |
| payload | TEXT(JSON) | 원본 불변 |
| client_meta | TEXT(JSON) | |
| status | TEXT | received\|stored(\|failed — 스키마상 값일 뿐, 현재 코드가 쓰지 않음) |
| collected_at | TEXT | 클라 수집 시각(마이그레이션 추가 컬럼) |
| received_at | TEXT | 서버 수신 시각(권위·동기화 커서) |
| processed_at | TEXT NULL | stored 시각 |
| — | — | **UNIQUE(task_id, stage)** |

인덱스(현재): `idx_collections_op(op_id)`, `idx_collections_received(received_at)` + UNIQUE`(task_id, stage)`. (`client_id`·`target` 인덱스는 없음.)

그 밖의 테이블: `sites`·`site_hosts`(`specs/16 §5`), `trials`, `recipes`(`specs/17 §5`), `targets`(런타임 사이트 등록), `tasks`.

## 스키마 (operators) — 주체 토큰 (`specs/15`)
| 컬럼 | 타입 | 비고 |
|---|---|---|
| op_id | TEXT PK | `op_<24hex>` (서버 발급, 유일) |
| label | TEXT | 운영자/용도(테스트 구분) |
| created_at / last_seen | TEXT | |

## 스키마 (clients) — 도메인별 세션 (`specs/15`)
| 컬럼 | 타입 | 비고 |
|---|---|---|
| client_id | TEXT PK | `c_<16hex>.<unixms>` (랜덤·GA식) |
| op_id | TEXT | 소속 주체 |
| ua | TEXT | 마스킹 대상(지문 아님, 요청 헤더) |
| first_seen / last_seen | TEXT | |
| seen_count | INTEGER | 재방문 횟수 |

> 지문 컬럼 없음 — 통합은 op_id 토큰이 담당.
레포 메서드: `issue_operator(label) -> op_id`, `upsert_client(op_id, client_id, meta) -> ClientProfile`, `get_client(client_id)`, `profile_by_op(op_id) -> {op_id, domains, collection_count, first_seen, last_seen}`.
수집 조회: `list_collections(op_id=None, limit=50, *, target=None)`(WebUI 데이터 탭·내보내기, `received_at` 내림차순), `sync_delta(op_id, since=None, *, site_id=None)`(`sync.js`는 요청 페이지의 site_id로 항상 좁힌다, `received_at` 오름차순; status로 거르지 않음 — 커서가 `received_at`이라 received 행을 건너뛰면 커서가 그 뒤로 넘어간 다음 stored 가 되어도 다시 내려가지 않아 영구 누락된다), `delete_collection(task_id, stage)`, `purge_older_than(days)`, `reprocess_received()`, `last_client_url(op_id)`.

## 동시성·무손실 (NFR 신뢰성)
- **WAL 모드** + `synchronous=NORMAL`. `journal_mode=WAL`은 DB 파일 전역 영속 설정이므로 **`init_db` 1회**로 충분(매 연결 재설정 불필요).
- **`PRAGMA busy_timeout=5000`(★ D-sqlite-busy):** 쓰기 라이터는 이상적으로 단일(큐 소비자)이지만, write-ahead가 **동기 커밋**을 요구하므로 현실은 **collect 핸들러 직접쓰기(received) + 워커쓰기(stored)** 두 라이터다. 동시 쓰기 락 경합 시 즉시 실패(`SQLITE_BUSY`) 대신 최대 5s 대기·재시도 → 버스트 시 간헐 500 방지.
- 블로킹 sqlite3 호출은 `run_in_executor`로 비동기화.
- `upsert(status="received")`는 **동기 커밋 보장**(write-ahead). 반환 전 디스크 반영.
- **기동 자동 복구(★ D-boot-recover):** `reprocess_received()`는 `status='received'` 행을 `stored`로 전이(`processed_at` 기록). lifespan이 **워커 기동 직전 자동 호출** → 재시작 후 정체분 무손실 복구(`00 §4.3-4`). 현 워커가 status 전이만 하므로 status-only 복구로 동치. **워커에 변환/부가처리가 추가되면 재검토 트리거**(reprocess가 그 처리를 건너뛰지 않도록 큐 재적재로 전환).

## 에러 정책
- DB 오류는 삼키지 않고 상위로 전파(API가 500+errors 처리).
- 손상 행/JSON 파싱 실패는 로깅 후 해당 레코드 skip하지 말고 `failed` 표시(데이터 추적 유지). *미구현* — 현재 `failed`를 쓰는 코드 경로가 없다(워커 적재 3회 실패도 `received` 유지, `specs/40`).

## Negative (하지 말 것)
- ❌ payload 가공·정규화 후 저장(원본 불변 — 재처리 가능성 보존).
- ❌ 멀티 라이터 동시 쓰기(WAL이어도 단일 라이터 원칙).
- ❌ 단일 `task_id` UNIQUE(2단계 collect와 충돌 — 반드시 `(task_id,stage)`).

## SQLite 한계 (★ 기본값 — 명시) 와 옵션 PostgreSQL (✅ D-pg-optional, v1.2.0 구현됨)

**기본은 SQLite**(무비용·무설정·이식성). 아래 한계를 README·`specs/19`에 명시한다.

| SQLite 한계 | 영향 | 회피 |
|---|---|---|
| 파일 기반·단일 노드 | 다중 호스트 공유 불가 | Postgres |
| 단일 라이터(WAL) 직렬화 | 쓰기 볼륨 병목 | Postgres |
| 연결 풀 없음(요청마다 connect/close, `db.py`) | connect 오버헤드 | Postgres 풀 |

**옵션 PostgreSQL 지원 — 동일 인터페이스 교체(API/도메인 무변경, `adapters/store/postgres_repo.py`):**
- **선택 = `DB_URL` 스킴.** `sqlite:///...`(기본) | `postgresql://...`/`postgres://...` →
  `api/deps.py:get_repo()`가 `db.is_postgres_url()`로 `SqliteCollectionRepository` /
  `PostgresCollectionRepository` 팩토리 분기. 두 구현은 **동일 공개 메서드 시그니처**를
  제공하며, 핸들러(`admin.py`·`calibrate.py`·`identity.py`·`collect.py`)는 유니언 타입
  `api/deps.py:CollectionRepo`로 DI 받아 mypy가 양쪽 구현의 메서드 존재를 상시 검증한다.
- **선택 의존성:** `arachne[postgres]` extra(`asyncpg`) — 기본 설치엔 미포함(무비용 원칙 유지).
  `db.py`는 `asyncpg`를 **함수 내부에서만** import해 SQLite 전용 설치의 임포트를 깨지 않는다.
- **PG 구현 — 컬럼 타입은 SQLite와 동일하게 TEXT 유지(★ 설계 결정, JSONB 아님):** payload/
  client_meta 등을 스펙 초안은 JSONB로 제안했으나, 실제로는 SQLite와 **동일하게 TEXT +
  `json.dumps`/`json.loads`**로 구현했다. 이유: 두 백엔드가 완전히 동일한 직렬화 경로를
  공유해야 두 구현의 동작이 갈릴 여지가 없다(JSONB로 가면 네이티브 dict 왕복과 TEXT
  왕복이 미묘하게 달라질 위험). Postgres의 JSON 연산자로 직접 쿼리할 필요가 실제로
  생기면 그때 JSONB 마이그레이션을 재검토(선점 금지).
- **연결 풀링:** `db.py:get_pg_pool(dsn)`이 프로세스 전역 캐시(dsn별 1개, `asyncpg.create_pool`).
  풀은 **생성 시점의 이벤트 루프에 묶이는 asyncpg 제약**이 있어(sqlite `_queue`/`_repo` 싱글톤과
  같은 함정, `main.py` lifespan 주석 참조), 캐시된 풀의 루프가 현재 실행 루프와 다르면 폐기 후
  재생성한다(여러 `asyncio.run()`이 각자 새 루프를 만드는 테스트 환경에서 실제로 발생·수정됨).
- **`UNIQUE(task_id,stage)` 동일 멱등:** `INSERT ... ON CONFLICT (task_id, stage) DO UPDATE`로
  SQLite의 `ON CONFLICT ... DO UPDATE`와 동일 계약.
- **동일 Golden Test 재사용:** `GT-store-pg`(`tests/integration/test_postgres_repo.py`)가
  SQLite의 `GT-2`(upsert→get 라운드트립·멱등·stats)와 동일 계약을 실제 PostgreSQL 컨테이너로
  검증 + operator/client/site/target/recipe/purge/reprocess 전 메서드 표면. `arachne[postgres]`
  미설치이거나 `ARACHNE_PG_TEST_DSN`(기본 `postgresql://postgres:postgres@localhost:5432/postgres`)에
  접속 불가하면 **자동 skip**(`live`처럼 사람 승인이 필요한 게 아니라 순수 환경 문제라 opt-in
  마커로 배제하지 않고 런타임에 판단).

## Golden Test 매핑
- **GT-store**(≡`GT-2`, `tests/integration/test_store.py`) : upsert→get 라운드트립, (task_id,stage) 멱등(2회 upsert→1건), stats 카운트.
- **GT-store-pg** : 위와 동일 계약을 PostgreSQL 백엔드로 재검증(§ 위 참조).
> 테스트 라벨은 `GT-2`(units.json에 `GT-store`는 없음)·`GT-store-pg`.
