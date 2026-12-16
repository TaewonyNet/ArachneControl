# 10. Command API — 페이로드 발행

**책임:** 등록된 타겟에 대해 task_id를 발급하고 수집 스크립트/행동을 발행한다.
**모듈:** `src/arachne/api/v1/command.py` · 계약 `domain/schemas.py:TaskPayload`
**연관:** 북마크릿 진입점(`GET /agent/loader.js`)·식별은 `specs/15`. command은 payload 발행만 담당.
> v2(`specs/16`): 발행 = `script` 하나 → **타입 검증된 커맨드 시퀀스**(Pydantic union). 아래 계약은 v1 기준.
**카운터:** `published`는 **여기(발행 시)** 증가(`specs/06`, D-counter).

---

## 입출력 Contract

### GET `/agent/payload?target=<host>`
**성공 200** (`TaskPayload`):
```json
{
  "task_id": "9f1c0b3e-...-uuid4",
  "target": "example.com",
  "version": 3,
  "script": "return { title: document.querySelector('h1')?.innerText }",
  "actions": [{"type": "scroll", "args": {"to": "bottom"}}, {"type": "click", "selector": "#more"}],
  "collect_endpoint": "/api/v1/collect",
  "ttl_seconds": 300
}
```
- `task_id`: 매 요청 새 uuid4.
- `script`/`actions`/`version`: `settings.TARGETS[target]`에서 조회(`docs/specs/50` 타겟 등록).
- ~~`sig`~~: **제거됨**(D-hmac-drop, `specs/08 §6`) — 응답에 키 자체가 없다.

### GET `/agent/payload.js?target=<host>` (CSP 우회)
**성공 200**, `Content-Type: application/javascript`:
```js
_aaq.push({ "task_id": "...", "target": "example.com", ... });   // 동일 TaskPayload를 JS 리소스로
```
- 타겟 CSP의 `connect-src` 제약을 받지 않도록 `<script src>`로 로드 가능.

## 에러 정책
| 상황 | 코드 | 응답 |
|---|---|---|
| `target` 미등록 | **404** | `{"detail": "Target not registered"}` |
| `target` 쿼리 누락 | **422** | FastAPI 검증 오류 |
| 타겟 설정 손상(dict 아님) | **500** | `{"detail": "Invalid target configuration"}` |

## 상태 관리
- **무상태.** task 발행만 하고 서버에 세션/쿠키 저장 안 함(Zero-Footprint).
- `published` 카운터 증가는 **수집 단계가 아니라 발행 시** 한다 — `command.py`(payload/payload.js 발행 시)에서만 증가, `collect.py`는 증가시키지 않는다(D-counter, `specs/06`).

## Negative (하지 말 것)
- ❌ 미등록 타겟에 임의 스크립트 발행(화이트리스트 우회) 금지.
- ❌ `script`를 서버가 실행 금지(클라이언트 컨텍스트 전용).
- ❌ 검증 없는 `sig` 필드 부활(D-hmac-drop — 무결성이 필요하면 서명·검증·테스트가 있는 실기능으로).

## Golden Test 매핑
- **GT-1** 발행: 등록 타겟 → 200 + 필수필드(task_id·script·actions·collect_endpoint·`ttl_seconds=300`), `sig` 키 부재. 미등록 → 404. target 누락 → 422.(`tests/integration/test_api.py::test_command_api_registered_target` 외 2건)
- **GT-1b** *(라벨 없음 — `test_api.py::test_command_api_csp_js_fallback`이 검증)* CSP변형: `/agent/payload.js` → 200 + `application/javascript` + `_aaq.push(` 포함.
> 테스트 함수/도크에 `GT-1` 문자열 명시(추적성, verify 게이트가 검사).
