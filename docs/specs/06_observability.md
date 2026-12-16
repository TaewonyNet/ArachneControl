# 06. Observability — 카운터·로깅·상태 (관측성 NFR)

**책임:** 파이프라인 상태/카운터/로그를 노출해 사후 추적을 가능케 한다.
**모듈:** `api/deps.py:TelemetryTracker`, `api/v1/status.py`, 전역 로깅.
**해소:** 리뷰 A4·D6·B3.

---

## 카운터 의미 (★ D-counter — 의미 고정)
| 카운터 | 증가 시점 | 모듈 |
|---|---|---|
| `published` | **command가 payload 발행할 때** | `api/v1/command.py` |
| `received` | collect 수신(PUT/beacon) 진입 시 | `api/v1/collect.py` |
| `stored` | worker가 status=stored 적재 시(+기동 복구 `reprocess_received`) | `main.py` worker·lifespan |
| `errors` | 저장/큐/워커 예외 시 | 전역 |
| `queue_dropped` | 큐 포화(maxsize 초과)로 publish 드롭 시 | `adapters/queue/memory_queue.py` |
| `rate_limited` | rate-limit(429)으로 요청 거부 시(`specs/08 §7`) | `adapters/rate_limit.py` |

> **카운터 6개**(published·received·stored·errors·queue_dropped·rate_limited). `queued`는 두지 않음(R-d).
> `published`는 위 표대로 command 발행 시에만 증가(D6 해소) — collect는 `received`만 증가한다.
> **`queue_dropped`(★ D-boot-recover)**: 드롭돼도 데이터는 write-ahead로 `received` 보존되고
> 기동 복구/`/admin/reprocess`로 stored 전이된다. 카운터 0 초과 = **워커 적체 신호**(관측).

## `/status` 응답 (관측성 노출)
```json
{"published": N, "received": N, "stored": N, "errors": N, "queue_dropped": N, "rate_limited": N,
 "version": "<VERSION 파일>", "base_url": "<터널/공개 URL|null>", "tunnel_mode": "<상태>",
 "ui_enabled": true}
```
- `version`은 **`VERSION` 파일을 읽어** 반환(하드코딩 금지, D2/A4). 읽기 헬퍼는 `arachne/__init__.py:_detect_version()` 1곳(→ `__version__`) — 설치본(wheel)엔 `VERSION`이 없어 패키지 메타데이터로 폴백, 둘 다 없으면 `unknown`.
- `ui_enabled`는 `settings.ENABLE_UI`(`specs/05`).
- 동시성: `TelemetryTracker`는 `threading.Lock`으로 보호(현 구현 유지).

## `/metrics` (v1.2.0, ★ P2 export 로드맵 1차 해소)
`GET /metrics`(공개, `api/v1/metrics.py`)가 `/status`와 동일한 `TelemetryTracker`를
Prometheus 텍스트 노출 형식(exposition format v0.0.4)으로 재노출한다. 새 무거운 의존성
(`prometheus_client`) 없이 카운터 6개 + `arachne_build_info{version="..."}` 게이지만
직접 구성(과설계 금지 — 지금 필요한 건 이 정도뿐). 재시작 시 소실되는 인메모리 값이라는
한계는 `/status`와 동일(§ 아래 로드맵 표 참조, 지속 텔레메트리는 스크레이퍼/백엔드가 소유).

## 로깅 규약
- 로거 `logging.getLogger("arachne.<module>")`. 포맷 `%(asctime)s [%(levelname)s] %(name)s: %(message)s`.
- 레벨은 `main.py`가 `logging.basicConfig(level=logging.INFO)`로 고정(설정 가능한 `LOG_LEVEL` envvar는 아직 없음 — 필요 시 `specs/05` 로드맵 참조).
- **민감정보 마스킹:** payload 원문·client_meta.ua·세션류는 로그에 전체 출력 금지(길이/해시 또는 요약).
- 핵심 이벤트 로깅: payload 발행(task_id·target), collect 수신(task_id·stage), worker consume/stored, 모든 error(+컨텍스트 task_id·stage·스택).

## 운영 Runbook (B3, 최소)
> 기동·테스트·스모크 등 **실행 명령은 매뉴얼 단일 출처** → `docs/95_MANUAL.md`. 여기선 관측 관점만.
- 기동 후 `GET /health` 200 확인(명령은 매뉴얼 §4). WebUI 로그/상태는 `/ui` ④ 로그 확인·`/admin/logs`.
- 상태 점검: `GET /status`의 `received==stored`(처리 적체 0), `errors==0`.
- 적체/오류 시: 로그에서 `errors` 컨텍스트(task_id) 추적 → 해당 stage 상태(`GET /api/v1/collect/{task_id}`) 확인.
- 미적재(received에 멈춤): 재시작 시 **기동 자동 복구**(로그 "기동 복구: received N건 → stored")로 해소됨. 그래도 남으면 워커 생존(로그 "worker started")·단일 프로세스 확인 후 `POST /admin/reprocess`. `queue_dropped > 0`이면 큐 적체(maxsize)이므로 발행 속도/워커 처리량 점검.

## 관측성 export 로드맵 (P2 — 서비스 운용)

현 관측성은 **인메모리 카운터 6개 + 인메모리 로그 버퍼**라 **재시작 시 소실**은 여전하나,
`/metrics`(Prometheus 노출)로 외부 스크레이프는 가능해졌다(아래 표).
서비스화 시 아래를 추가(현 `/status`·`/admin/logs`는 유지).

| 항목 | to-be | 비고 |
|---|---|---|
| ✅ **메트릭 export(1차)** | `GET /metrics`(Prometheus) — 카운터 6종 + build_info | v1.2.0 구현(위 § 참조). op별·엔드포인트별 세분 지표는 후속 |
| **구조적 로그** | JSON 라인 로그(옵션) + 상관키(task_id·op·client_id) | 집계/검색 가능 |
| **지속 텔레메트리** | 재시작 간 누적은 메트릭 백엔드가 소유(앱은 무상태) | 앱은 순간값만(Prometheus가 스크레이프로 누적) |

> 한계 명시는 `specs/19 §1`. 외부화(메트릭 백엔드)는 인터페이스 교체로 앱 코드 영향 최소.

## Negative
- ❌ stdout/로그에 payload 원문 덤프 ❌ version 하드코딩 ❌ 예외 조용히 삼키기(error 카운터 누락).
- ❌ 인메모리 카운터를 영속 지표로 오인(재시작 소실 — export 백엔드가 누적 소유).

## Golden Test 매핑
- **GT-status** *(미등록 — `scripts/units.json`·테스트에 라벨 없음)*: 발행/수집/적재 후 `/status` 카운터가 의미대로 증가, `version`이 VERSION 파일과 일치.
- **GT-metrics**: `tests/integration/test_metrics.py` — `/metrics`가 카운터 6종+build_info를 노출하고,
  collect 후 `arachne_received_total`이 실제 증가(`/status`와 같은 소스임을 실증).
