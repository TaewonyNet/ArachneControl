# 30. Store — 영속화 어댑터 (SQLite)

**책임:** 수집 봉투를 멱등·무손실로 적재하고 stage별 조회·통계를 제공한다.
**모듈:** `src/arachne/adapters/store/{db.py, sqlite_repo.py}` · 인터페이스 `domain/interfaces.py:ICollectionRepository`

---

## 인터페이스 Contract
```python
class ICollectionRepository(ABC):
    async def upsert(self, envelope: CollectionEnvelope, status: str) -> None: ...
    async def get(self, task_id: str) -> list[CollectionRecord]: ...   # ★ read model(status 포함)
    async def stats(self) -> dict[str, int]: ...
```
- ★ `get`은 **`CollectionRecord`**(envelope + `status`·`received_at`·`processed_at`·`orphan`)를 반환한다(`00_ARCHITECTURE §4.2`, D-readmodel). 조회 API의 status 노출 근거. *현 반환형(envelope만) → 확장 대상(P0)*.
- `upsert(status="stored")` 시 `processed_at` 기록.

## 스키마 (collections)
| 컬럼 | 타입 | 비고 |
|---|---|---|
| id | INTEGER PK | |
| op_id | TEXT | ★ 주체 귀속(도메인무관, `specs/15`) |
| client_id | TEXT | 도메인별 세션 |
| task_id | TEXT | 사이클(action↔script 매개) |
| stage | TEXT | "action"\|"script" |
| target | TEXT | |
| payload | TEXT(JSON) | 원본 불변 |
| client_meta | TEXT(JSON) | |
| status | TEXT | received\|stored\|failed |
| received_at | TEXT | |
| processed_at | TEXT NULL | stored 시각 |
| — | — | **UNIQUE(task_id, stage)** |

인덱스: `(op_id)`, `(client_id)`, `(task_id)`, `(target)`.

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
레포 메서드: `issue_operator(label) -> op_id`, `upsert_client(op_id, client_id, meta) -> ClientProfile`, `get_client(client_id)`, `profile_by_op(op_id) -> {domains, count, ...}`.

## 동시성·무손실 (NFR 신뢰성)
- **WAL 모드** + `synchronous=NORMAL`. `journal_mode=WAL`은 DB 파일 전역 영속 설정이므로 **`init_db` 1회**로 충분(매 연결 재설정 불필요).
- **`PRAGMA busy_timeout=5000`(★ D-sqlite-busy):** 쓰기 라이터는 이상적으로 단일(큐 소비자)이지만, write-ahead가 **동기 커밋**을 요구하므로 현실은 **collect 핸들러 직접쓰기(received) + 워커쓰기(stored)** 두 라이터다. 동시 쓰기 락 경합 시 즉시 실패(`SQLITE_BUSY`) 대신 최대 5s 대기·재시도 → 버스트 시 간헐 500 방지.
- 블로킹 sqlite3 호출은 `run_in_executor`로 비동기화.
- `upsert(status="received")`는 **동기 커밋 보장**(write-ahead). 반환 전 디스크 반영.
- **기동 자동 복구(★ D-boot-recover):** `reprocess_received()`는 `status='received'` 행을 `stored`로 전이(`processed_at` 기록). lifespan이 **워커 기동 직전 자동 호출** → 재시작 후 정체분 무손실 복구(`00 §4.3-4`). 현 워커가 status 전이만 하므로 status-only 복구로 동치. **워커에 변환/부가처리가 추가되면 재검토 트리거**(reprocess가 그 처리를 건너뛰지 않도록 큐 재적재로 전환).

## 에러 정책
- DB 오류는 삼키지 않고 상위로 전파(API가 500+errors 처리).
- 손상 행/JSON 파싱 실패는 로깅 후 해당 레코드 skip하지 말고 `failed` 표시(데이터 추적 유지).

## Negative (하지 말 것)
- ❌ payload 가공·정규화 후 저장(원본 불변 — 재처리 가능성 보존).
- ❌ 멀티 라이터 동시 쓰기(WAL이어도 단일 라이터 원칙).
- ❌ 단일 `task_id` UNIQUE(2단계 collect와 충돌 — 반드시 `(task_id,stage)`).

## SQLite 한계 (★ 기본값 — 명시) 와 옵션 PostgreSQL (★ D-pg-optional)

**기본은 SQLite**(무비용·무설정·이식성). 아래 한계를 README·`specs/19`에 명시한다.

| SQLite 한계 | 영향 | 회피 |
|---|---|---|
| 파일 기반·단일 노드 | 다중 호스트 공유 불가 | Postgres |
| 단일 라이터(WAL) 직렬화 | 쓰기 볼륨 병목 | Postgres |
| 연결 풀 없음(요청마다 connect/close, `db.py`) | connect 오버헤드 | Postgres 풀 |

**옵션 PostgreSQL 지원 — 동일 인터페이스 교체(API/도메인 무변경):**
- **선택 = `DB_URL` 스킴.** `sqlite:///...`(기본) | `postgresql://...` → `get_repo()`가 스킴으로
  `SqliteCollectionRepository` / `PostgresCollectionRepository` 팩토리 분기.
- **선택 의존성:** `arachne[postgres]` extra(asyncpg/psycopg) — 기본 설치엔 미포함(무비용 원칙 유지).
- **PG 구현:** payload/client_meta는 **JSONB**, 연결 **풀링**, `UNIQUE(task_id,stage)` 동일 멱등.
- **동일 Golden Test 재사용:** `GT-store`를 `DB_URL` 파라미터화로 SQLite·PG 양쪽 실행(PG는 CI opt-in).

## Golden Test 매핑
- **GT-store** : upsert→get 라운드트립, (task_id,stage) 멱등(2회 upsert→1건), stats 카운트.
  - **(향후)** `DB_URL` 파라미터화 — SQLite 기본 + PostgreSQL(opt-in) 동일 계약 통과.
> 테스트에 `GT-store`(또는 GT-2 연계) 명시.
