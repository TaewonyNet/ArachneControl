# 40. Queue & Worker — 비동기 적재 (received → stored)

**책임:** 수신 봉투를 버퍼링하고, 백그라운드 워커가 소비해 `status=stored`로 전이한다.
**모듈:** `src/arachne/adapters/queue/memory_queue.py`, `src/arachne/main.py:background_queue_worker`
**인터페이스:** `domain/interfaces.py:IIngestQueue`

> ★ **이 모듈이 "이음새(seam)"다.** 부품 테스트만으론 검증 안 됨 — E2E 실행 시드(`tests/e2e`·`tests/integration`)로 증명.

---

## 인터페이스 Contract
```python
class IIngestQueue(ABC):
    async def publish(self, envelope: CollectionEnvelope) -> None: ...
    async def consume(self) -> CollectionEnvelope: ...   # FIFO, await 대기
```
1차 구현 `InMemoryQueue` = `asyncio.Queue(maxsize=DEFAULT_MAX_QUEUE=10000)` 래퍼. `publish`는 `put_nowait` — 가득 차면 경고 로그 + `queue_dropped` 증가 후 드롭(예외 없음).

## 워커 동작 (main.py lifespan)
```
on startup(lifespan):
  init_db()
  (터널/공개 URL 결정, 토큰 배너 — specs/21·08)
  deps._queue = deps._repo = None   # 큐·리포를 현재 이벤트 루프에 새로 바인딩
  reprocess_received()         # ★ D-boot-recover: 정체 received → stored 자동 복구(+stored 카운터)
  asyncio.create_task(worker)
  RETENTION_DAYS>0 이면 retention worker 도 생성(specs/08 §3)
worker loop:
  env = await queue.consume()
  for attempt in 1..3:         # 유계 재시도(일시 DB 오류 흡수)
    try: repo.upsert(env, status="stored"); telemetry.increment("stored"); break
    except: 백오프(0.5*attempt)
  else: telemetry.increment("errors")   # 3회 실패 → received 유지(재처리 대상)
on shutdown: 워커가 안전한 지점(큐 대기 중)으로 돌아올 때까지 대기(최대 5s) → worker.cancel()
```
- ✅ **D-worker-safe-cancel(v1.2.1):** `worker.cancel()`을 워커가 DB 작업(`run_in_executor` 경유
  sqlite 스레드) 중일 때 호출하면, 취소된 스레드는 멈추지 않은 채(`concurrent.futures`는 이미
  실행 중인 작업을 취소 못 함) `get_db_session_ctx`의 커넥션 close가 같은 커넥션을 다른
  스레드가 여전히 쓰는 도중 실행돼 세그폴트할 수 있었다(`check_same_thread=False`가 허용하는
  레이스, 실측 재현). `asyncio.shield()`도 `asyncio.Runner.close()`의 `_cancel_all_tasks()`가
  루프의 모든 태스크를 무차별 강제취소해 못 막는다. **수정:** lifespan shutdown이 워커의
  `asyncio.Event`(DB 작업 중엔 clear, 큐 대기로 돌아오면 set)를 먼저 기다린 뒤에만 cancel()한다
  (`main.py:_wait_worker_idle`). `background_retention_worker`도 동일 패턴.
- **단일 이벤트 루프·단일 프로세스 전제**(NFR: 내부·소규모). `uvicorn --workers >1` 금지(각 프로세스 큐 분리됨).

## 상태 관리·무손실
- `received`(API write-ahead) → worker가 `stored`로 UPSERT. 워커 실패해도 **원본은 received로 보존**(무손실 불변식).
- **유계 재시도(3회 + 백오프):** 일시 DB 오류로 인한 유실 방지. 최종 실패 시 `errors` 증가 + `received` 보존.
- **기동 자동 복구(★ D-boot-recover):** lifespan이 워커 기동 **직전** `reprocess_received()` 호출 → 재시작/크래시로 큐 휘발해 `received`에 멈춘 건을 자동 `stored` 전이. 수동 `POST /admin/reprocess`도 유지(`specs/30`·`00 §4.3-4`).
- **큐 포화 드롭(`queue_dropped`):** `publish`는 `maxsize` 초과 시 드롭(backpressure)하되 **데이터는 write-ahead로 received 보존** → 기동 복구/reprocess로 stored. 드롭은 `queue_dropped` 카운터로 관측(`specs/06`).
- **DLQ는 3차:** 영속 DLQ/변환 워커 도입 시, status-only reprocess를 큐 재적재로 전환(`specs/30` 재검토 트리거).

## 에러 정책
- `consume` 취소(CancelledError) = 정상 종료(shutdown).
- 그 외 예외 = `errors` 카운터 + 로깅 후 **루프 지속**(전역 정지 금지).

## Negative (하지 말 것)
- ❌ 다중 워커/다중 프로세스(단일 라이터·단일 큐 원칙 — `specs/30`).
- ❌ 워커에서 원본 payload 변형.
- ❌ "stored 됐다"를 워커 로그만으로 단언 — 조회 API status로 확인(`specs/20`).

## 확장 포인트
- `RabbitMqQueue`/`KafkaQueue`로 교체 + Celery 워커(3차). 동일 인터페이스·동일 시드 GT 재사용. DLQ는 그때 활성화.

## Golden Test 매핑
- **GT-queue**(부품, `tests/unit/test_queue.py` — units.json엔 미등록 라벨): publish→consume FIFO·maxsize 초과 드롭.
- **GT-seed**(이음새, `tests/integration/test_gt_seed.py`): 앱을 **lifespan ON**으로 띄워 collect → 잠시 후 조회 시 `status=="stored"` **AND** `/status.stored` 증가. *(부품 테스트로는 절대 안 잡히는 합류 검증)*
> 테스트에 `GT-queue`/`GT-seed` 명시.
