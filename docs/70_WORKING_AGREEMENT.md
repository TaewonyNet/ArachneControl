# 70. 작업 방침 (Working Agreement)

> golbin "작업 방침 문서" — 코드/테스트/QA의 *방법*. 구체·체크리스트 위주, 모호어 금지.

---

## 1. 코드 스타일
- Python 3.10+ 타입힌트 필수(`|`, `list`, `dict`). `from __future__ import annotations` 허용.
- 모듈 로거 `logging.getLogger("arachne.<module>")`. stdout 로그는 무방(웹서버). 민감정보(payload 원문·세션) **마스킹**.
- `pathlib.Path` over `os.path`. `subprocess`는 인자 리스트.
- 함수 1개 = 1책임. **30~40줄 초과 함수는 분리.** 중복 3회 = 추출(재사용).

## 2. 테스트 전략 (★ golbin 핵심: 유닛 + E2E 항상 함께)
- **모든 단위는 유닛 테스트** + **합류는 통합/E2E 테스트**로 *반드시 함께* 검증. 부품 green만으로 "동작" 보고 금지.
- 통합 테스트는 **lifespan을 반드시 기동**(worker 포함). `ASGITransport(app=app)`만 쓰면 lifespan이 안 떠 워커 미검증 → **금지**. `LifespanManager`/`TestClient`(컨텍스트) 또는 실서버 부트스트랩 사용.
- 테스트는 **GT-id를 함수명/도크에 명시**(예: `def test_collect_idempotent_GT2`). verify 게이트가 추적성 검사.
- 테스트는 결정적(시드 고정·로컬 픽스처·임시 DB 정리). 외부 네트워크 의존 0(수집 E2E의 타겟은 로컬 서빙).
- **허위 테스트 금지**: 지우면 실패해야 한다. `assert True`·항상통과 금지.

## 3. QA 관점 (구현 후 자가 점검 — `90_SNIPPETS` 18단계와 연계)
- **버그/엣지**: 빈 데이터·잘못된 봉투·stage 누락·네트워크 지연·중복 수신.
- **사이드이펙트**: 전역 싱글톤(repo/queue/telemetry) 동시성, 이벤트 루프 바인딩, 파일/DB 정리 누락.
- **보안**: 입력 검증, 화이트리스트 우회, 로그 민감정보, CORS 범위, `new Function` 범위 제한.
- **무손실**: write-ahead 순서, 워커 실패 시 데이터 잔존, 멱등키.

## 4. 관측성 (NFR)
- 상태 전이·카운터를 **API로 노출**(`/status`, 조회 status). 로그·status만으로 사후 추적 가능해야 함.
- 진행/통계는 `{received, published, stored, errors}` + 타이밍.

## 5. 커밋/PR
- 한 커밋 = 한 논리 단위. 자동 push 금지(사람 승인). 단위 종료마다 커밋 메시지로 변경 요약.

## 6. 하지 말 것 (Negative, 전역)
- ❌ 스펙 밖 산출물(골드플레이팅) ❌ 게이트 미통과 done 선언 ❌ critical 스킵 ❌ 예외 조용히 삼키기 ❌ 상시 장황 프롬프트(필요 시 스니펫 복붙).
