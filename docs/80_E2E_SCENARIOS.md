# 80. E2E / 시드 시나리오 (구체 동작 예시)

> ★ **이 문서가 "이음새"를 정의한다.** 모듈이 합쳐졌는지는 부품 GT가 아니라 여기 시나리오로 증명.
> golbin: "실제 동작 예시를 구체적으로 — AI가 '이렇게 동작해야 한다'를 명확히 알게."

---

## 데이터 정책 (실데이터 획득) — 확정: **둘 다**
- **기본(CI): 실 형태 로컬 픽스처.** 실타겟을 1회 캡처한 HTML을 로컬 HTTP로 서빙 → 결정적·부하 0.
- **승인 실타겟(운영 게이트): `m.nate.com` 랭킹.** 사용자 명시 승인됨. 실제 1회 수집 허용(자동 금지, 사람 트리거).
- 대상: **m.nate.com → 랭킹탭 → 본문 스와이프 → 내용 추출** (구체 SCENARIO-5).

---

## SCENARIO-1 (GT-seed) — 서버측 합류 증명 (Phase 1, lifespan ON)
> 부품이 아니라 **received→stored 전이**를 증명. 브라우저 없이 서버만.

```
GIVEN  앱을 lifespan ON으로 부팅(워커 동작), TARGETS={"example.com":{...}}
WHEN   PUT /api/v1/collect {task_id:T, stage:"action", payload:{items:7}}
THEN   202 즉시
AND    (≤1s 후) GET /api/v1/collect/T → stages[0].status == "stored"   # ★전이 단언
AND    GET /status → stored >= 1
```
- **반례(이게 빠지면 가짜green):** `ASGITransport`만 쓰면 worker 미기동 → status가 "received"에 멈춤. 그래서 **lifespan 필수**.

## SCENARIO-2 (GT-loss) — 무손실
```
GIVEN  lifespan ON
WHEN   action collect 성공 후 script 단계가 강제 실패(예: 잘못된 봉투)
THEN   GET /collect/T → action 레코드는 최소 "received"로 존재(유실 0)
```

## SCENARIO-3 (GT-E2E) — 실데이터 브라우저 전 사이클 (Phase 2, Playwright)
```
GIVEN  로컬 서버(lifespan ON) + 로컬 픽스처 페이지(real_page.html) 서빙
WHEN   헤드리스 브라우저로 픽스처 페이지 이동
AND    page.evaluate로 북마크릿/loader 주입
AND    클라이언트가 GET /agent/payload(.js)로 스크립트 수신(200)
AND    actions 수행 → collect(action) → script(DOM 파싱) → collect(script)  (2단계)
THEN   GET /collect/{task_id} → action·script 2건, payload가 실제 DOM 값과 일치
AND    각 stage status == "stored"
```
- 실데이터 일치: 픽스처의 알려진 DOM 값(예: `<h1>실제 제목</h1>`)이 수집 payload에 그대로.

## SCENARIO-4 (CSP 우회) — 비콘 경로
```
WHEN   fetch PUT 차단 가정 → GET /api/v1/collect.json?envelope=<urlenc JSON>
THEN   202 + 정상 적재(정상 PUT과 동일 결과)
```

---

## SCENARIO-5 (GT-real) — 실타겟 m.nate.com 랭킹 수집 (Phase 2, 운영 승인됨)
> 둘 다: **로컬 픽스처(CI 기본)** + **실타겟 1회(사람 승인 트리거)**. 동일 스크립트로 검증.

**타겟 등록** (`TARGETS`):
```json
{ "m.news.nate.com": {
    "version": 1,
    "entry": "https://m.news.nate.com/rank/list",
    "actions": [ {"type":"swipe","args":{"to":"bottom","times":3}} ],
    "script": "const items=[...document.querySelectorAll('li a[href*=\"/view/\"]')].map((a,i)=>{const li=a.closest('li'); const m=(li?li.textContent:'').match(/\\d+/); return {rank: m?+m[0]:i+1, title:a.innerText.trim(), url:a.href};}); return {ranking: items};"
} }
```
**흐름:**
```
m.nate.com → 랭킹탭(https://m.news.nate.com/rank/list)
 → 본문 스와이프(swipe ×N: 1-50위 영역 로드)
 → script 추출: ranking[] = {rank, title, url}
 → (옵션) ranking[0].url 진입 → 기사 본문 컨테이너 텍스트 추출(article_body)
```
**추출 Contract(payload):**
```json
{ "ranking": [ {"rank": 1, "title": "...", "url": "//m.news.nate.com/view/2026....?list=rank"}, ... ],
  "article_body": "(옵션) 1위 기사 본문 텍스트" }
```
**실측 셀렉터(고정):** 목록 항목 = `li a[href*="/view/"]` · title = `a.innerText` · url = `a.href`.
**확정 필요(캡처 시):** 기사 본문 컨테이너 클래스/id — 픽스처 캡처 시점에 고정(미상이면 ranking만으로도 GT 충족).
**픽스처:** `tests/fixtures/nate_rank_list.html`(rank/list 1회 캡처), `tests/fixtures/nate_article.html`(기사 1건). 로컬 서빙으로 결정적 검증.

```
GT-real(픽스처): 로컬 서빙된 nate_rank_list.html 대상 전 사이클 → payload.ranking 길이>=10,
                 각 항목 {rank,title,url} 형식·url에 "/view/" 포함, status=="stored".
GT-real(실타겟): 사람 승인 시 1회 실제 수집 동일 단언(@pytest.mark.live, CI 기본 skip).
```

### SCENARIO-5 라이브 구현 계약 (실 m.nate.com)
> 픽스처판은 완료(GT-E2E, CI). 아래는 **실타겟 라이브**(`@pytest.mark.live`, CI skip, `uv run pytest -m live`).
- **드라이버:** Scrapling `DynamicFetcher`(또는 `StealthyFetcher`, anti-bot 강하면) + `page_action` 콜백으로 실제 브라우저 제어.
- **CSP 우회:** nate는 CSP가 있으므로 `<script src>` 주입이 막힐 수 있다 → **loader 코드를 `page.evaluate`로 인라인 주입**(자동화 주입은 script-src 무관). loader의 collect `fetch`가 connect-src로 막히면 **이미지 비콘(`/api/v1/collect.json`)** 폴백(D-18, img-src).
- **법적 가드(`specs/08`):** 수집 전 `robots.txt` 확인, 요청 간 ≥1s, 1회 수동 트리거, 본문 미저장(순위·제목·url만).
- **타겟 등록:** `TARGETS["m.news.nate.com"]` = RANK_SCRIPT(동일 셀렉터). 진입 `https://m.news.nate.com/rank/list`.
- **단계 분해(각 1역할):** ① Scrapling으로 rank/list 로드(200·실DOM) ② `page.evaluate(RANK_SCRIPT)`로 **실 랭킹 추출**(≥10건·실제 제목·`/view/` url) — 핵심 단언 ③ (best-effort) loader 인라인 주입 → 우리 서버 collect → DB 적재 확인.
- **DoD:** ②가 green(실 nate DOM에서 우리 스크립트가 진짜 랭킹을 뽑음). ③은 CSP 의존이라 best-effort(실패 시 BLOCKER 기록, 비콘 폴백 시도).

## 게이트 연동
- SCENARIO-1·2 → Phase 1 완료 필수(`scripts/units.json`의 `GT-seed` 라벨로 강제).
- SCENARIO-3·5(픽스처) → **Phase 2 = GT-E2E**(CI, 게이트 필수). SCENARIO-4 → Phase 1 보강.
- **SCENARIO-5 라이브(GT-real)** → `@pytest.mark.live`, **게이트 skip**(승인 트리거 전용).
