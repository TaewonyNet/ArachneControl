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
1차 구현 `InMemoryQueue` = `asyncio.Queue` 래퍼.

## 워커 동작 (main.py lifespan)
```
on startup(lifespan):
  init_db()
  reprocess_received()         # ★ D-boot-recover: 정체 received → stored 자동 복구
  asyncio.create_task(worker)
worker loop:
  env = await queue.consume()
  for attempt in 1..3:         # 유계 재시도(일시 DB 오류 흡수)
    try: repo.upsert(env, status="stored"); telemetry.increment("stored"); break
    except: 백오프(0.5*attempt)
  else: telemetry.increment("errors")   # 3회 실패 → received 유지(재처리 대상)
on shutdown: worker.cancel() → drain/cancel
```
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
- **GT-queue**(부품): publish→consume FIFO·lifecycle.
- **GT-seed**(이음새, ★`docs/80`): 앱을 **lifespan ON**으로 띄워 collect → 잠시 후 조회 시 `status=="stored"` **AND** `/status.stored` 증가. *(부품 테스트로는 절대 안 잡히는 합류 검증)*
> 테스트에 `GT-queue`/`GT-seed` 명시.
