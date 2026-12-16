# 테스트 규격

테스트 개수는 목표가 아니다. **같은 동작을 여러 층에서 겹쳐 확인하지 않고, 느린 테스트는 그것밖에 못 잡는 것만 둔다.**

근거: Google 테스트 크기([test sizes](https://testing.googleblog.com/2010/12/test-sizes.html),
[SWE at Google 14장](https://abseil.io/resources/swe-book/html/ch14.html)) · Fowler
[Practical Test Pyramid](https://martinfowler.com/articles/practical-test-pyramid.html) · Kent C. Dodds
[Write tests. Not too many. Mostly integration.](https://kentcdodds.com/blog/write-tests) ·
[pytest good practices](https://docs.pytest.org/goodpractices.html).

## 1. 크기 = 무엇에 닿는가 (디렉터리가 정한다)

| 크기 | 위치 | 닿아도 되는 것 | 한 건 목표 | 마커 |
|---|---|---|---|---|
| **small** | `tests/unit/`, `src/arachne/client/ts/*.test.ts`·`src/arachne/ui/ts/*.test.ts`(bun) | 메모리만. 네트워크·DB·서버·브라우저 없음 | ≤ 100ms | `small` |
| **medium** | `tests/integration/` | 프로세스 안 앱(`TestClient`), 임시 SQLite, localhost | ≤ 1s | `medium` |
| **large** | `tests/e2e/` | 실제 uvicorn + 헤드리스 크롬 | ≤ 20s | `large` |
| live | `tests/e2e/test_*live*` | 외부 실사이트 | — | `live`(게이트 제외) |
| 수동 | `scripts/agent_eval.py` | 실제 에이전트(모델 비용) | — | 게이트 밖 |

- 크기 마커는 `tests/conftest.py` 가 디렉터리로 **자동** 으로 붙인다. 손으로 달지 않는다. 세 디렉터리 밖에 두면 수집 오류.
- `--strict-markers` — 등록 안 된 마커(오타)는 오류.
- 빠른 확인: `uv run pytest -m small` (수 초) · 전체: `uv run python scripts/verify.py`.
- 게이트는 파일 단위 병렬(`pytest -n auto --dist loadfile`, pytest-xdist)로 돈다 — 110초 → 약 30초.
  그래서 **테스트 파일끼리 상태를 공유하지 않는다**(고정 파일명·포트·전역 설정은 파일 안에서만, 포트는 빈 포트를 받는다).

## 2. 어느 층에 쓰나 — 가능한 한 아래로

1. 로직(분기·계산·파싱·정책)은 **small**. 외부를 직접 부르는 코드는 순수 함수로 떼서 small 로 만든다
   (예: `adapters/mcp/host_gate.py`, `client/ts/actions.ts`).
2. **medium** 은 "연결" 만 본다 — 엔드포인트가 그 로직을 실제로 부르는가, 응답 모양, 인증. 진입점마다 정상 1 + 대표 거부 1.
3. **large** 는 브라우저가 있어야만 드러나는 것만 — CSP, 팝업·창 이동, 북마크릿, 로더↔서버 왕복, 문서의 사용자 흐름(튜토리얼).
   HTTP 만 쓰는 확인은 large 에 두지 않는다.
4. 위층에서만 잡힌 버그 = 아래층 테스트가 빠졌다는 뜻. 고칠 때 **아래층 테스트를 먼저** 추가한다
   (예: 전체 재생 동시 실행 버그 → `actions.test.ts` 에 재현 테스트).
5. 같은 동작을 두 층에서 확인하지 않는다. 겹치면 아래층을 남긴다.

## 3. 예산 (게이트가 지킨다)

- large ≤ **25개**(live 제외), 게이트 전체 ≤ 2분 목표.
- 비율 목표(실행 건수): small ≥ 50%, large ≤ 15%. 이 프로젝트는 브라우저·서버 접착 코드가 많아 medium 이 두꺼운 것은 정상(트로피형).

## 4. 쓰는 법

- 이름: `test_<무엇이>_<어떻게 된다>_GT_<id>` — `GT-<id>` 는 `scripts/units.json` 의 golden test. 게이트가 매핑을 검사한다.
- 한 테스트 = 한 동작. 입력만 다르면 `@pytest.mark.parametrize`.
- 강한 단언(값 비교·`pytest.raises`). "예외 안 남" 만 보는 테스트 금지.
- 시간: `sleep` 고정 대기 대신 조건 대기(`until(...)`), 시계는 주입·monkeypatch.
- 외부 의존(네트워크·모델)은 small/medium 에서 가짜로. 실제로 붙는 확인은 live·수동.

## 5. 새 테스트를 추가하기 전 체크

- [ ] 이 동작을 이미 확인하는 테스트가 있나(같은 층/다른 층)? → 있으면 그걸 고친다.
- [ ] 한 층 아래로 내릴 수 있나?
- [ ] large 라면, 브라우저 없이는 정말 안 드러나나?
