# 07. Testing Harness — 테스트 하네스 계약

**책임:** 유닛 + 통합/E2E를 결정적으로 돌리는 픽스처·관례. **이음새(worker) 검증을 보장.**
**해소:** 리뷰 D1·D2·D8·A5. 방침은 `docs/70_WORKING_AGREEMENT.md`.

> ★ 핵심 결함(D1): 현 통합테스트가 `ASGITransport(app=app)`만 써서 **lifespan 미기동 → worker 미동작 → 가짜green**. 본 스펙이 이를 금지·교정한다.

---

## 디렉터리
```
tests/
├─ conftest.py              # 공통 픽스처(임시DB·TARGETS·lifespan)
├─ unit/                    # 부품(GT-store, GT-queue, GT-config, GT-1 일부)
├─ integration/             # 합류(GT-2,3,loss,seed,status)
├─ e2e/                     # Playwright(GT-E2E, GT-real)
└─ fixtures/
    ├─ real_page.html
    ├─ nate_rank_list.html  # m.news.nate.com/rank/list 1회 캡처
    └─ nate_article.html
```

## ★ lifespan 기동 픽스처 (D-test-lifespan, 필수)
통합/E2E는 **반드시 lifespan을 띄워** worker가 돌게 한다:
```python
# 권장(무의존): starlette TestClient — 컨텍스트 매니저로 쓰면 lifespan(init_db+worker) 실행됨
from fastapi.testclient import TestClient
with TestClient(app) as c:           # ← lifespan 기동(worker 동작)
    c.put("/api/v1/collect", json=...)
# (선택) async가 필요하면 asgi-lifespan(LifespanManager) 추가 — 기본은 TestClient로 의존성 추가 없이
```
- **금지:** lifespan 없이 collect→stored 단언(워커가 없어 영원히 received).
- 적재 대기: 폴링(`await until stored, timeout=2s`)으로 단언(고정 sleep 지양).

## 픽스처 데이터
- 임시 DB: `settings.DB_URL = sqlite:///<tmp>.db`, 테스트 전후 `.db/.db-wal/.db-shm` 정리.
- `TARGETS`: 테스트용 등록(example.com + 캡처 nate). 실타겟은 별도(아래).

## 마커
- `@pytest.mark.live` : 실타겟(m.nate.com) 실제 수집. **CI 기본 skip**, 사람 승인 시 `-m live`로만 실행(`specs/08`).
- `@pytest.mark.e2e` : Playwright 필요.

## GT-id 라벨 규약 (verify 게이트 추적성)
- 테스트 함수명 또는 도크스트링에 GT-id 명시: `def test_..._GT_seed():` 또는 `"""GT-seed: ..."""`.
- 게이트(`scripts/verify.py`)가 GT 라벨 **존재**를 검사(문자열). → **올바른 테스트에 붙여야** 추적성이 진짜다.

### ★ GT-id ↔ 테스트 정본 매핑 (라벨 오부착 금지)
| GT | 의미 | 붙일 테스트(정본) |
|---|---|---|
| GT-1 | payload 발행(command) | `test_api.py::test_command_api_registered_target` |
| GT-2 | 수집 수신·멱등 | `test_api.py::test_collection_flow_and_query` (또는 store upsert 멱등) |
| GT-3 | 2단계(action↔script) 일치·조회 | 2-stage 수집 후 stage별 일치 단언 테스트 |
| GT-loss | write-ahead 무손실 | `test_api.py` write-ahead 적재 테스트 |
| GT-seed | worker→stored 이음새 | `test_gt_seed.py` |
| GT-loader/register/correlate | 식별 | `test_identity.py` 해당 |
| GT-E2E | 브라우저 풀 사이클 | `tests/e2e/test_e2e_cycle.py` |
> GT-3 정본이 없으면 2-stage 일치 테스트를 신설해 붙인다(가짜 라벨 금지).

## swipe 액션 테스트(D8)
- 픽스처(jsdom/정적 HTML): `swipe`는 `scroll`과 동등 처리로 검증.
- 실브라우저(Playwright): 터치 스와이프(`page.touchscreen`/마우스 드래그)로 1-50위 로드 확인.

## Negative
- ❌ lifespan 없이 합류 단언 ❌ `assert True`/항상통과 ❌ 외부 네트워크 의존(`live` 제외) ❌ 테스트 간 DB 누수.

## Golden Test 매핑
- 본 하네스가 GT-seed/GT-E2E/GT-real을 *실제로 합류 검증*하도록 보장. (`docs/80_E2E_SCENARIOS.md`)
