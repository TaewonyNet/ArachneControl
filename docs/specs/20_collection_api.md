# 20. Collection API — 수집 수신·조회·상태

**책임:** 수집 데이터를 무손실 수신(write-ahead)하고, stage별로 조회·상태 노출한다.
**모듈:** `src/arachne/api/v1/collect.py`, `status.py`, 관리 조회·내보내기 `admin.py` + `domain/export.py` · 계약 `CollectionEnvelope`

---

## 입출력 Contract

### PUT `/api/v1/collect` (정상 경로)
요청(`CollectionEnvelope`):
```json
{
  "op_id": "op_a1b2c3...",
  "client_id": "c_3f9a....1716950400000",
  "task_id": "9f1c...uuid4",
  "stage": "action",
  "target": "m.news.nate.com",
  "collected_at": "2026-05-31T00:00:00Z",
  "payload": { "items": 7 },
  "client_meta": { "url": "https://...", "ua": "..." }
}
```
- 식별자 3종(`specs/15`): **`op_id`(주체·도메인무관·필수)** · `client_id`(세션·필수) · `task_id`(사이클). loader가 항상 채움. `op_id`/`client_id` 누락·형식 위반(`SafeId`) 시 **422**.
- **크기 상한:** `payload`를 JSON으로 직렬화한 길이가 `MAX_ENVELOPE_BYTES`(256KB) 초과면 **413**(+`errors`).
- **`collected_at` 정규화(D-collected-utc):** `field_validator(mode="before")`로 naive datetime은 UTC-aware로 채운다(오프셋 일관 — `Z`≡`+00:00`). 이미 tz-aware면 무가공. 레코드마다 포맷이 갈리지 않도록(`00 §4.2`).
**성공 202**: `{"task_id": "...", "stage": "action", "status": "queued"}`
**처리 순서(불변):** ① `repo.upsert(envelope, status="received")` 동기 커밋(write-ahead) → ② `queue.publish(envelope)` → ③ 202.

### GET `/api/v1/collect.json?envelope=<urlenc JSON>` (CSP 우회 비콘)
- 본문을 URL 인코딩 JSON으로 받아 동일 처리. **성공 202**. 파싱 실패 → 422. `envelope` 문자열이 256KB 초과 → 413.

### GET `/api/v1/collect/{task_id}` (조회 — read model)
**성공 200** — ★ `CollectionRecord`(status 포함, `00_ARCHITECTURE §4.2`):
```json
{
  "task_id": "9f1c...",
  "stages": [
    {"stage": "action", "status": "stored", "client_id": "c_...",
     "payload": {"items": 7}, "collected_at": "2026-05-31T00:00:00Z",
     "client_meta": {"url": "...", "ua": "..."},
     "received_at": "...", "processed_at": "..."}
  ]
}
```
- **요구사항:** 각 항목은 `CollectionRecord`(= envelope + `status`·`received_at`·`processed_at`). `repo.get`이 status를 담아 반환(`specs/30`).
- 조회(개인화): `GET /api/v1/collect/{task_id}` 외에 client별 조회는 `specs/15`(profile)·향후 확장.

### GET `/api/v1/sync.js?op=&target=&since=&cb=` (CORS-free 델타, `specs/16 §7`)
- **`target`(요청 페이지 호스트) 필수**(누락 422). 서버는 `resolve_site(target, auto=False)`로 그 사이트(별칭 포함)를 찾아 그 데이터만 준다 — 모르는 호스트면 빈 델타(사이트를 새로 만들지 않음). 로더가 응답을 그 페이지 localStorage에 쌓으므로 사이트 간 유출 차단(`specs/08 §7`).
- 응답: `cb({op, since, count, delta:[…]})`(JSONP, `cb`는 식별자 화이트리스트, 아니면 `arachneSync`).

### 관리 조회·내보내기 (admin 인증, `api/v1/admin.py`)
| 메서드 | 경로 | 역할 |
|---|---|---|
| GET | `/api/v1/collections?op=&target=&limit=50` | 최근 수집(최대 500). 각 행에 `source`(site/extract)·`record_count`·`records`(앞 20건) |
| GET | `/api/v1/collections/export?format=csv\|json&op=&target=&limit=5000` | 레코드 하나 = 한 줄(최대 50000행). 열 = `received_at`·`target`·`source` + 수집 필드. CSV는 BOM + 수식 주입 방지(`domain/export.py`) |
| DELETE | `/api/v1/collections?task_id=&stage=` | 1건 삭제 |

### 식별 정책 (D-opid / D-clientid / D-taskid)
- **주체 귀속 = `op_id`**(도메인 넘는 통합, `specs/15`). 수집은 op_id에 귀속 적재. `op_id` 미등록 토큰이면 적재하되 경고 로깅(lazy-upsert는 운영자 발급분만).
- `client_id`=도메인별 세션 매개, `task_id`=사이클 매개(orphan 판정 폐기, 임의 task_id 수용).

### GET `/status`
```json
{"published": 1, "received": 1, "stored": 1, "errors": 0, "queue_dropped": 0, "rate_limited": 0,
 "version": "<VERSION 파일 값>", "base_url": null, "tunnel_mode": "disabled", "ui_enabled": true}
```
- `version`은 `arachne.__version__`(`_detect_version()`이 루트 **`VERSION` 파일을 읽음**) — 하드코딩 금지, `specs/19 §5`. `tunnel_mode`는 `static`/`pending`/`disabled`/…(`specs/21`).
- 카운터는 **6개**(`published·received·stored·errors·queue_dropped·rate_limited`, D-metrics·D-ratelimit).

## 에러 정책
| 상황 | 코드 |
|---|---|
| 봉투 스키마 위반(stage 누락 등) | **422** + 사유 로깅 |
| payload/envelope 256KB 초과 | **413** + `errors` 카운터 |
| 비콘 JSON 파싱 실패 | **422** |
| 저장/큐 예외 | **500** + `errors` 카운터 |
| 조회 시 task 없음 | **404** |

## 상태 관리 (핵심)
- 멱등키 **(task_id, stage)** — 같은 stage 재수신은 UPSERT(레코드 1건).
- 상태 전이: `received`(이 API) → `stored`(worker, `specs/40`). 적재 3회 실패 시 `failed`로 바꾸지 않고 `received`로 남긴다(기동 복구·`POST /admin/reprocess` 대상).
- 교정 `extract` 회신은 이 API를 거치지 않고 `action-result.json`이 바로 `stored`로 저장한다(`specs/17 §4`).
- 카운터(★D-counter): collect는 `received`(수신)만 증가. **`published`는 command 발행 시**(`command.py`)만 증가 — collect는 관여하지 않는다. 카운터는 6개(`published·received·stored·errors·queue_dropped·rate_limited`, `specs/06`).

## Negative (하지 말 것)
- ❌ 큐 publish를 **upsert(received)보다 먼저** 하기(무손실 불변식 위반).
- ❌ 조회 응답에서 `status` 누락(관측성 위반 — 이음새 깜깜이).
- ❌ `version` 하드코딩.
- ❌ payload 내부 구조 강제 검증(봉투만 검증, 내부는 자유 JSON).

## Golden Test 매핑
- **GT-2** 수신·적재: PUT(action) → 202 → DB에 1건. 동일 (task_id,stage) 2회 → 1건(멱등). `.json` 비콘 경로도 동일.
- **GT-3** 일치: 발행→action·script 2회 수집→조회 시 **stage별 payload 일치** + 각 항목 `status` 존재.
- **GT-loss** 무손실: script 단계 강제 실패 시에도 action 레코드는 `received` 이상으로 적재(2단계 flush).
> 테스트에 `GT-2`/`GT-3`/`GT-loss` 문자열 명시(추적성).
