# 95. 운영·테스트 매뉴얼 (Runbook)

> Arachne를 **설치 → 테스트 → 빌드 → 기동 → 한 사이클 검증**까지 실행하는 실무 매뉴얼.
> 모든 명령은 이 디렉터리(`ArachneControl/`) 기준. 툴체인은 **uv 전용**(OS 무관, 재현성).
> 여기 적힌 명령은 실서버·실 네이트로 동작 확인된 것들이다(VERSION 1.4.0). 단, `-m live`
> 테스트는 실제 외부 사이트(Nate) 상태에 의존하므로 그쪽 CSP/마크업 변경 시 개별 실패할
> 수 있다 — 그래서 완료 게이트(`scripts/verify.py`)에서 제외돼 있다(§1).

---

## ⚡ 가장 쉬운 시작 — WebUI

3줄이면 끝. 서버 띄우고 브라우저로 `/ui` 열면 클릭만으로 다 된다.

```bash
uv sync
DB_URL="sqlite:////tmp/arachne.db" uv run uvicorn arachne.main:app --app-dir src --port 8000
# 브라우저에서 http://127.0.0.1:8000/ui 접속
```

**WebUI(`/ui`) 탭 — 코드·curl 불필요:**
1. **현황** — 운영 북마크릿·등록 사이트·수집 데이터·처리/오류 + 사용 흐름.
2. **북마크릿** — 생성(op_id + 초록 북마크릿 2종 → 북마크 바 드래그) + 운영중 목록. 일반형은
   `<script src>`로 로더를 불러오는 경량형(대부분 사이트에서 충분) — 대상 사이트 `script-src`가
   외부 스크립트를 막으면(도메인 화이트리스트·nonce/hash형 CSP) 4초 뒤 "로더 연결 실패" `alert()`가
   뜬다. 그럴 땐 **CSP 우회형**(로더 전체를 북마크릿 본문에 직접 실행)을 대신 쓴다 — 단, 로더
   기동만 우회할 뿐 폴링(명령 수신)까지 막힌 사이트에선 화면 하단에 빨간 배너(`#__arachne_connfail`)
   가 뜬다(재연결되면 자동으로 사라짐). 상세: `docs/00_ARCHITECTURE.md` `D-csp-script-src`.
3. **교정** — 라이브 제어 콘솔(액션 타임라인 → 추출 레시피). ← 실수집 핵심(아래 전용 절).
4. **사이트** — 호스트+셀렉터+필드 등록/수정/삭제(레시피 없이 단순 collect 발행용).
5. **데이터** — 수집 데이터 사이트·op_id 필터 조회 + **⬇ CSV·⬇ JSON** 내려받기(`GET /api/v1/collections/export`).
6. **로그** — 서버 인메모리 로그.

> 기본 흐름: ② 북마크릿 생성→북마크바 등록 → 대상 페이지에서 클릭 → ③ 교정에서 액션·추출
> 레시피 작성·저장 → 이후 자동 수집 → ⑤ 데이터 확인. **북마크릿은 한 번만 등록하면 영구 사용.**
> - 북마크릿에 든 것은 **서버 주소 + 북마크릿 ID(op, DB 에 저장)** 뿐이다(관리 토큰은 없음). 서버를 다시 켜도 그대로 쓴다.
> - 다시 만들어야 하는 때: ① 서버 주소가 바뀜(포트 변경, 임시 터널 — 고정하려면 `PUBLIC_URL`) ② DB 를 지움
>   ③ CSP 우회형만: 로더 코드가 북마크릿 안에 들어 있어 로더가 업데이트되면 다시 받는다.
> - 재시작마다 바뀌는 것은 **관리 토큰**(관리 화면 `?token=`, MCP 등록 헤더)뿐 — `ADMIN_TOKEN` 으로 고정
>   (한 줄 설치는 `~/.arachne/env` 에 자동으로 넣는다).
> ※ **실 공개 사이트는 공개 URL(터널)이 필수** — 아래 "실 공개 사이트 사용" 절.

아래는 자동화/CI·세부 운영을 위한 상세 매뉴얼이다.

---

## 🌐 실 공개 사이트 사용 — 공개 URL 필수 (★ 실측 결론)

`m.news.nate.com` 같은 **공개 https 사이트**에 붙이려면 **서버가 공개 URL이어야 한다.**
**localhost는 https여도 안 됨** — 브라우저의 **Private Network Access**가 *공개 페이지 →
사설/로컬(127.0.0.1)* 리소스 로드를 차단하기 때문(CSP·self-signed 문제가 아니다).
실측: self-signed https-localhost로도 차단, **cloudflared 공개 URL로 바꾸니 실 네이트 수집 성공**.

**방법 A — 서버 내장 터널(권장, 한 줄):** `ENABLE_TUNNEL=1`이면 서버가 기동 시 cloudflared
quick tunnel을 백그라운드로 띄우고 공개 URL을 `/status.base_url`·기동 로그·WebUI에 노출한다.

```bash
ENABLE_TUNNEL=1 DB_URL="sqlite:////tmp/arachne.db" ARACHNE_PORT=8000 \
  uv run uvicorn arachne.main:app --app-dir src --port 8000
#   → 로그에 "🌐 공개 URL: https://<랜덤>.trycloudflare.com" + WebUI 접속 URL 출력
#   → 확인: curl -s http://127.0.0.1:8000/status | grep base_url
```

**방법 B — 외부 cloudflared(수동, plain http 서버):**

```bash
# 1) 서버는 plain http(터널이 https 종단). 프록시 헤더 신뢰로 base_url 보정.
DB_URL="sqlite:////tmp/arachne.db" \
  uv run uvicorn arachne.main:app --app-dir src --port 8000 --forwarded-allow-ips="*"
# 2) (다른 셸) cloudflared 무계정 quick tunnel → 공개 https URL
cloudflared tunnel --url http://localhost:8000   # → https://<랜덤>.trycloudflare.com
```

> ⚙️ **터널 토글:** 기본은 **OFF(로컬 전용)**. `ENABLE_TUNNEL=1`로 임시 공개 HTTPS opt-in,
> `DISABLE_TUNNEL=1`은 kill-switch(우선). `PUBLIC_URL=https://…`는 정적 도메인(최우선).
> ⚠️ **quick tunnel은 임시(테스트·HTTPS 구성)용** — 재시작마다 URL 변경. **정상 서비스**는
> 고정 HTTPS 인증서 + 인바운드(`PUBLIC_URL` 또는 리버스 프록시/로드밸런서)가 있어야 한다.

1. 브라우저로 **공개 URL `/ui`** 접속(`https://<랜덤>.trycloudflare.com/ui`).
2. 북마크릿 생성(이제 공개 URL 로더를 부름) → 북마크 바에 등록.
3. 대상 공개 https 페이지에서 북마크릿 클릭 → 🟢 연결 → 교정.

> ⚠️ 터널은 서버를 **공개 노출**한다. 테스트 끝나면 cloudflared **Ctrl+C**로 종료.
> 자동화 검증: `uv run pytest -m live`(서버+터널+실 네이트 전자동, `test_live_tunnel_nate.py`).

### 🔐 외부 노출 시 인증 (ADMIN_TOKEN) — 기본 ON(secure-by-default)

관리 인증은 **기본 켜져 있다(Jupyter식).** `ADMIN_TOKEN`을 설정하지 않아도, 기동 시
**랜덤 토큰이 자동 생성**되어 **콘솔(stdout)에 접속 URL과 함께 1회 출력**된다
(`src/arachne/api/deps.py`·`main.py`). 무인증으로 열려 있던 과거 fail-open은 폐기됐다.

```
🔑 Arachne WebUI:  https://<랜덤>.trycloudflare.com/ui?token=<생성된 토큰>
   (토큰 고정: ADMIN_TOKEN env. 무인증: ARACHNE_DISABLE_AUTH=1)
```

기동 로그 그 줄의 URL을 한 번 클릭하면 WebUI가 토큰을 localStorage에 영속한다(이후 자동 인증).

**토큰 결정 우선순위(`effective_admin_token()`):**
1. `ADMIN_TOKEN` env 설정 → 그 값(재시작 간 안정. 운영 권장). **DISABLE_AUTH보다 우선.**
2. 미설정 → 기동 시 자동 생성(`secrets.token_urlsafe(24)`, 재시작마다 갱신).
3. `ARACHNE_DISABLE_AUTH=1` → **무인증**(신뢰된 로컬 전용. 기동 시 경고 로그). 외부 노출 금지.

```bash
# 재시작 간 안정 토큰을 쓰려면 명시 지정(이 값을 컨트롤러만 안다)
ADMIN_TOKEN="$(openssl rand -hex 16)" DB_URL="sqlite:////tmp/arachne.db" \
  uv run uvicorn arachne.main:app --app-dir src --port 8000 --forwarded-allow-ips="*"
```

> 🔒 토큰은 **콘솔에만** 찍힌다 — 인메모리 로그(`/admin/logs`)·감사 로그로 새지 않는다
> (회수 방지). 토큰 비교는 timing-safe(`secrets.compare_digest`).

**토큰을 두는 곳 = 명령을 내리는 "컨트롤러"쪽, 1회만.** 매 요청 입력이 아니다.

| 자격 | 정체 | 운반 위치 | 입력 빈도 |
| :--- | :--- | :--- | :--- |
| `op_id` | 세션 식별("누구냐") | **북마크릿에 자동 내장**(`loader.v2.js?op=`) | 0회(op 1번 발급 시 박힘) |
| `ADMIN_TOKEN` | 제어 권한("내릴 수 있냐") | **컨트롤러** — WebUI는 `?token=`/`X-Admin-Token`, MCP/에이전트는 env | 0~1회 |

> ⛔ **ADMIN_TOKEN을 북마크릿/로더에 넣지 마라.** 북마크릿은 **타겟 사이트 페이지
> 컨텍스트**에서 실행되므로 토큰이 그 사이트에 노출된다 → 토큰 의미 상실. `op_id`도 로더
> `src` URL에 보이므로(타겟이 op_id를 봄) **제어는 op_id 비밀성이 아니라 ADMIN_TOKEN으로
> 막아야** 한다 — 그래서 토큰은 브라우저 밖에 있어야 한다.
>
> 데이터 평면(브라우저가 쓰는 `/agent/poll.js`·`/api/v1/*.json`·`PUT /collect`)은 무인증이라
> 토큰이 필요 없다 — 토큰이 필요한 건 명령을 **발행**하는 쪽뿐이다.

**터널 공개 노출 체크리스트:** ① `ADMIN_TOKEN`을 **명시 지정**(자동 생성 토큰은 재시작마다
바뀌므로 운영은 고정 토큰 권장) → ② `ALLOW_ORIGINS`를 `*` 대신 실제 출처로 제한 →
③ `ARACHNE_DISABLE_AUTH`를 **켜지 말 것** → ④ 테스트 종료 시 cloudflared **Ctrl+C**로 터널 닫기.

### 슬라이딩 리스트(캐러셀)·여러 페이지 추출 팁
- **먼저 `extract` 한 번을 시도**: 대부분의 리스트는 항목이 **이미 DOM에 다 있어**
  (가로 스크롤이라도) 한 번에 전부 잡힌다. (m.news.nate.com 실측 47개 링크 DOM 상존)
- 일부가 **지연 로딩**될 때만 `swipe` 단계 추가: `swipe`(selector=캐러셀, times=N) → `extract`.

> 참고: `scripts/gen_cert.py`(self-signed https)는 *로컬 직접 테스트*용으로만 남겨둠 —
> 공개 사이트엔 PNA 때문에 무효.

## 🛠 교정 콘솔 — 액션 레시피 (실수집의 핵심)

`/ui` → **교정** 탭(북마크릿 행의 "교정"). 변형 액션 시퀀스 → 추출 레시피를 만든다.
1. 대상 페이지에서 북마크릿 클릭 → **🟢 연결됨**(어드민 교정창 떠 있는 동안만 폴링).
2. **액션 타임라인**에 단계 추가 — `click`·`scroll`·`hover`·`wait`·`drag`·`swipe`·`type`(변형) →
   `extract`·`read_clipboard`(실험적)·`fetch_image`(실험적, "🖼 바이너리 업로드" — 이미지 한정
   아님, `img` 요소의 `src`만 있으면 어떤 바이너리든) 또는 **`🪟 iframe 추출`**(`frame_extract`,
   같은 출처 상세 URL) / **`🪟 iframe 전면 순회`**(`frame_tour`, 다중 상세). 액션을 고르면 그
   액션에 맞는 입력칸만 나온다(v1.3.0, 액션마다 칸 의미가 다르던 구버전 폼 대신 스키마 기반 폼
   — "빠른 시작" 프리셋 3종으로 자주 쓰는 조합을 즉시 추가 가능). `fetch_image`가 성공하면
   결과 카드 아래 **"바이너리 업로드 결과"** 패널에 blob_id·content-type·크기·다운로드 링크가
   뜨고, 이미지면 미리보기까지 인라인 렌더된다.
   - 셀렉터는 필드 옆 **🎯 픽** 버튼으로 무장 후 **페이지 요소 클릭**(패턴 자동 캡처) 또는 직접 입력.
     캡처되면 무장된 칸에 바로 채워지고 대상 페이지의 픽 모드는 자동으로 꺼진다.
   - 대상은 **새 탭에서 열기**로 연다(팝업 창엔 북마크바가 없어 북마크릿을 못 누름). 연결 전에는
     교정 카드에 **연결 안내**(이 op 의 북마크릿 버튼 포함)가 보이고, 🟢 연결되면 접힌다.
   - **📱 모바일 창으로**: 연결된 뒤 크기(iPhone·Galaxy·태블릿)를 골라 누르면 대상 탭에 파란 버튼이
     뜬다 → 클릭하면 그 크기의 창이 열리고 연결이 그 창으로 넘어간다(같은 출처라 로더 주입 가능).
     폭만 모바일이고 UA 는 데스크톱 — UA 로 모바일 페이지를 주는 사이트는 개발자 도구 기기 모드.
     CSP 우회형 연결은 넘길 수 없다.
3. 단계마다 **[테스트]** → 그 액션만 실행, **행위 검증**(요소 수·DOM 변화 등) 표시. 추출 계열
   액션은 대상 페이지에서 매칭 요소가 **초록으로 하이라이트**되고, "결과가 대상 페이지에
   표시됨" 안내 배너의 **[확인하기]**로 그 창을 바로 볼 수 있다.
4. 단계 **행을 클릭하면 그 자리에서 펼쳐져 편집**(인라인), **드래그로 순서 변경**(↑/↓도 유지),
   **⎘로 복제**해 비슷한 단계를 빠르게 추가.
5. **[전체 재생]** → 변형 시퀀스 끝까지 → **추출 목록 미리보기**.
6. **[레시피 저장]**(이름+호스트) → `site_id`에 귀속, **사이트당 여러 개**.

### 🪟 iframe 페이지 제어 추출 (v1.1.0 — 목록→상세 이동형 사이트)
목록에서 상세로 **실제 이동(click)** 하면 최상위 문서가 바뀌며 로더가 언로드돼 **교정 세션이 끊긴다.**
`frame_extract`/`frame_tour`는 **같은 출처 상세 URL을 iframe으로 로드**해 그 안에서 추출하므로 최상위
문서는 그대로다(세션 비단절). cross-origin은 클라·서버 양쪽에서 거부.
- **`frame_extract`**: 상세 URL 1개를 숨김 iframe으로 로드·추출·즉시 제거. WebUI 드롭다운 `🪟 iframe 추출`.
- **`frame_tour`**: 상세 URL 여러 개를 **전면(전체화면) iframe 하나**로 차례 이동하며 각각 추출
  (`POST /agent/action`, `{"action":"frame_tour","urls":[…],"selector":"h1","fields":["text"],"dwell_ms":…}`).
  실측: 북마크릿 1회로 실 m.news.nate.com 최신뉴스 상위 10개를 전면 순회하며 본문 획득(`tests/e2e/test_live_nate_bookmarklet.py`, `-m live`).
- 실패는 실패로 알린다: 상세 페이지가 4xx/5xx 면 `ok:false, error:"http_<코드>"`(Navigation Timing 의
  `responseStatus` — 지원 안 하는 브라우저는 판정 생략). `frame_tour` 전체 `ok` 는 한 페이지라도 성공했을 때만 true.
- 연습: 튜토리얼 상점의 상품 링크가 실제 상세 페이지(`/tutorial/item/1`~`10`, 제목 `h1.title`·가격 `.price`)다.
- 상세: [`docs/specs/22_frame_extract.md`](specs/22_frame_extract.md).

보안 경계: 교정 액션은 **화이트리스트만**(`click/drag/scroll/hover/wait/swipe/type/extract/read_clipboard/fetch_image/frame_extract/frame_tour`
+ MCP 전용 읽기 `observe` — 페이지 구조·셀렉터 후보 요약, 타임라인엔 없음),
`script`(eval) 금지 — `type`도 텍스트를 값으로만 입력칸에 채울 뿐 코드를 실행하지 않는다.
`read_clipboard`(실험적)는 clipboard-read 권한 사전 승인 + 호출 시점 탭 포커스가 둘 다
있어야만 동작 — 둘 다 브라우저가 강제하는 조건이라 자동화로 우회 불가.
`fetch_image`(실험적)는 로그인 세션에 묶인 바이너리(이미지 한정 아님)를 로더가 쿠키 포함해서
fetch한 뒤 `<img src>` GET 비콘으로 청크 분할 업로드(`GET /api/v1/blob-chunk.json`, D-blob-chunk
— CSP `connect-src`가 막혀도 `img-src`는 통과하는 경우가 많아 항상 이 경로만 씀) — 운영자는
`GET /agent/blob/{id}`(admin 인증)로 회수. (`POST /agent/blob`도 서버에 무인증으로 남아있지만
로더는 호출하지 않음 — 향후 확장 브리지 전용, `docs/specs/23_extension_bridge.md`.)
MCP `run_recipe`도 발행 시점에 각 step을 이 화이트리스트로 **재검증**한다.

---

## 🔒 보안 동작 요약 (운영 전 숙지)

이번 하드닝으로 바뀐/강화된 동작. 외부 노출·OSS 사용 전 반드시 이해할 것.

| 항목 | 동작 | 운영 메모 |
|---|---|---|
| **관리 인증** | 기본 ON(자동 토큰, 콘솔 출력). fail-open 폐기 | 위 §🔐. 고정 토큰=`ADMIN_TOKEN` |
| **토큰 노출** | 콘솔에만 출력, `/admin/logs` 미노출, timing-safe 비교 | 로그 파일 캡처로도 회수 불가 |
| **`script` 커맨드(클라 eval)** | **기본 차단.** 로더 src에 `?allowScript=1` 명시 시에만 실행 | 아래 ⚠️ |
| **`read_clipboard` 액션(실험적)** | 로더 src에 `?requestClipboard=1` 명시 시에만 시작 시 권한 프롬프트 유도 | 사람이 직접 "허용" 눌러야 함 |
| **`beacon` 커맨드** | 송출 대상(`to`)을 **서버 오리진으로 제한**(임의 외부 exfil 차단) | 타 도메인 비콘은 드롭+경고 |
| **`/agent/loader.js?op=`** | `op`를 화이트리스트 정규화(`op_<hex>`) — 반사형 JS 인젝션 차단 | 비정상 op는 `unknown` 폴백 |
| **기동 자동 복구** | 재시작 시 `received`에 멈춘 수집을 자동으로 `stored` 전이(무손실) | 수동 `/admin/reprocess`도 유지 |
| **큐 포화** | 드롭 시 `/status.queue_dropped` 카운터 증가(관측), 데이터는 `received` 보존 | 0 초과면 워커 적체 신호 |
| **MCP 가드** | host allowlist(기본 `localhost,127.0.0.1,::1` 만 — `MCP_HOST_ALLOWLIST`, 빈 값=전부 거부)·동시성 상한·rate·TTL + 좀비 슬롯 자동 청소 | `domain/mcp_policy.py` 상수 |
| **Rate-limit** | 전 엔드포인트 분당 상한(기본 600, `op` 쿼리파라미터 우선 키) | `RATE_LIMIT_PER_MINUTE=0`으로 비활성 |
| **데이터 보존정책** | 기본 무제한 보존(`RETENTION_DAYS=0`). `N>0` 설정 시 `N`일 지난 수집 데이터 자동 정리 | 수동 `POST /admin/retention/purge?days=N` |
| **`/metrics`** | Prometheus 텍스트 노출 형식으로 카운터 6종+build_info 재노출(공개) | `/status`와 같은 소스 |

> ⚠️ **`script` 커맨드 opt-in:** 컨트롤 서버 응답을 클라가 `new Function`으로 실행하는
> escape-hatch는 신뢰 경계 전체를 서버로 끌어올린다(RCE 표면). 그래서 **기본 비활성**이며,
> 정말 필요할 때만 운영자가 북마크릿/로더 `src`에 `&allowScript=1`을 직접 붙여 opt-in 한다.
> 미허용 상태에서 `script` 커맨드가 오면 클라는 `console.warn` 후 무시한다.

> ⚠️ **`read_clipboard` 액션(실험적) opt-in:** 클립보드는 다른 앱의 민감한 내용을 담고
> 있을 수 있어 기본 비활성이다. 북마크릿/로더 `src`에 `&requestClipboard=1`을 붙이면 로더
> 시작 시 `navigator.clipboard.readText()`를 1회 호출해 브라우저 네이티브 권한 프롬프트를
> 띄운다 — 결과는 버리고 오직 프롬프트 노출용이며, 승인 여부는 전적으로 사람의 클릭에
> 달려있다(자동화가 대신 누를 수 없음). 승인 후에도 `read_clipboard` 호출 시점에 그 탭이
> 포커스 상태가 아니면 실패한다(`docs/specs/17_live_calibration.md` §2).

---

## 0. 사전 준비 (1회)

```bash
# 1) uv 설치 (없으면)
curl -LsSf https://astral.sh/uv/install.sh | sh
# Windows: powershell -c "irm https://astral.sh/uv/install.ps1 | iex"

# 2) 의존성 설치 (pyproject.toml + uv.lock 단일 진실원)
uv sync

# 3) E2E용 헤드리스 브라우저 (최초 1회)
uv run playwright install chromium
```

- 시스템 `python`/`pip`/`pytest` 직접 호출 금지(버전 드리프트). 항상 `uv run …`.
- v2 클라이언트 빌드용 `bun`은 dev/CI 스텝에만 필요(서버 런타임은 Node 무의존).

---

## 1. 완료 게이트 — "done의 정의"

**완료 판정은 오직 이 한 줄의 exit 0 으로만 한다.**

```bash
uv run python scripts/verify.py
```

게이트가 검사하는 것(`scripts/units.json` + AST 사실검사):
- `units` 의 모듈 파일 존재(스킵 금지) · `golden_tests` GT-id 라벨 추적성 · GT 매핑 깊이
- `pytest` exit 0 · `ruff check` exit 0 · `mypy` exit 0 · `tsc`(로더·UI 타입 검사) · `bun test`(JS 단위) exit 0
  (bun 이 없으면 JS 단계는 skip)
- assert 밀도 ≥ `min_assert_count` · 약한-단언 린트(GT 테스트가 강단언 보유)
- **보안 사실검사**(AST): 엔드포인트 인증 가드 · 인증 secure-by-default · HMAC 死코드 부재 ·
  토큰 클라 비유출 · WebUI 토큰 영속 · MCP allowlist/scriptless/동시성 가드
- 생성물 신선도(`commands.d.ts`·`loader.v2.js`·`loader.v2.iife.js`·`ui/ts/actions.gen.d.ts`·`ui/schema.js`·`ui/app.js` 빌드 최신)
- large(e2e) 테스트 수 ≤ 25(`docs/TESTING.md` §3)

`✅ VERIFY OK` + exit 0 이면 DoD 충족. 그 전에 VERSION 승격·done 선언 금지.

---

## 2. 테스트 실행

```bash
uv run pytest -q                                   # 전체(라이브 제외, addopts=-m 'not live')
uv run pytest tests/unit -q                        # 단위만
uv run pytest tests/integration -q                 # 통합만
uv run pytest tests/e2e -q                         # E2E(실브라우저)
uv run pytest tests/e2e/test_e2e_v2.py -q          # v2 커맨드 런타임 E2E만
uv run pytest tests/integration/test_siteid_sync.py -q   # site_id·동기화만

# 특정 테스트 하나
uv run pytest tests/e2e/test_e2e_v2.py::test_e2e_v2_04_full_roundtrip_command_collect_stored -q
```

### 라이브(실타겟) 테스트 — 게이트에서 제외, 수동 승인 트리거
```bash
uv run pytest -m live -q     # 실제 m.news.nate.com 등 외부 타겟. 네트워크 필요.
```
- `test_live_tunnel_nate.py`: **서버+cloudflared 터널+실 네이트**를 전자동으로 — 공개 URL을
  만들어(PNA 우회) 로더 주입→extract→실데이터 검증. 요구: `cloudflared` 설치 + 네트워크.
  (공개 노출이므로 수동 트리거. 터널 파싱 로직은 `GT-tunnel` 단위테스트로 상시 가림.)

### PostgreSQL 백엔드 테스트 — 접속 가능하면 자동 실행, 아니면 자동 skip
```bash
uv sync --extra postgres    # asyncpg 설치(1회)
docker run -d --rm -e POSTGRES_PASSWORD=postgres -p 5432:5432 postgres:16-alpine
ARACHNE_PG_TEST_DSN=postgresql://postgres:postgres@localhost:5432/postgres \
  uv run pytest -m postgres -v   # tests/integration/test_postgres_repo.py (GT-store-pg)
```
- `live`와 달리 사람 승인이 필요한 게 아니라 순수 환경 문제라 addopts로 배제하지 않는다 —
  `asyncpg` 미설치이거나 DSN에 접속 불가하면 그냥 skip(CI 기본 통과, 로컬에서 opt-in 검증).

### MCP 서버 테스트 — `arachne[mcp]` 설치돼 있으면 기본 스위트에 포함, 없으면 자동 skip
```bash
uv sync --extra mcp
uv run pytest tests/e2e/test_e2e_mcp_server.py -v   # GT-mcp-server — 실 mcp 클라이언트 왕복
```
- `postgres`와 같은 원칙: 사람 승인이 아니라 패키지 설치 여부 문제라 `pytest.importorskip`으로
  자동 skip. 실 uvicorn 서버(ASGITransport 아닌)가 필요해 `tests/e2e/`에 위치.

### Golden Test 지도
| GT | 범위 | 위치 |
|---|---|---|
| GT-1·2·3·loss·seed | v1 발행·수신·멱등·무손실·이음새 | `tests/integration` |
| GT-loader·register·correlate | 식별(op_id·client_id) | `tests/integration/test_identity.py` |
| GT-E2E | v1 실브라우저 한 사이클 | `tests/e2e/test_e2e_cycle.py` |
| GT-cors | CORS 가드(credentials=False) | `tests/integration/test_cors.py` |
| GT-cmd·dts | v2 커맨드 계약 + 타입 codegen | `tests/unit/test_commands.py` |
| GT-interp·build | v2 인터프리터 빌드 산출물 | `tests/unit/test_client_build.py` |
| GT-E2E-v2 | v2 서버제어 한 사이클(실브라우저) | `tests/e2e/test_e2e_v2.py` |
| GT-siteid·sync | site_id 인덱스 + 동기화 | `tests/integration/test_siteid_sync.py` |

---

## 3. 브라우저 쪽 빌드 (로더 · 관리 UI)

`loader.ts`(인터프리터)나 관리 UI(`src/arachne/ui/ts/`)를 수정했을 때 재빌드. **산출물은 체크인**하고, 게이트가
원본과 같은지 검사한다(다르면 실패).

```bash
bun install --frozen-lockfile   # 개발 의존성(happy-dom·typescript, 최초 1회)
bash scripts/build_client.sh
```
| 산출물 | 원본 | 방법 |
|---|---|---|
| `client/loader.v2.js`(ESM) · `loader.v2.iife.js`(IIFE, CSP 우회형 북마크릿) | `client/ts/loader.ts`·`actions.ts`·`dom_utils.ts` | `bun build` |
| `ui/ts/actions.gen.d.ts` | `domain/actions.py`(Pydantic) | `scripts/gen_ui_types.py` |
| `ui/schema.js`·`ui/app.js` | `ui/ts/schema.ts`·`app.ts` | `tsc`(스크립트 모드 — 인라인 핸들러가 전역 함수를 쓴다) |

**v1 `loader.js`는 절대 덮어쓰지 않는다.**

### 기능과 화면의 경계
기능(수집·교정·재생·저장·내보내기)은 전부 서버 API 에 있고, 관리 UI 는 그 API 의 클라이언트다. 같은 기능을 MCP
에이전트·스크립트가 UI 없이 쓴다. 레시피 재생도 서버 한 곳(`POST /agent/replay`, MCP `run_recipe` 와 같은
`domain.actions.parse_steps`)이다. UI 의 액션 입력 칸 정의(`ui/ts/schema.ts`)는 화면 전용이지만 `toPayload` 가
생성 타입(`actions.gen.d.ts`)에 묶여 있어, 서버 모델과 어긋나면 `tsc`(게이트)가 실패한다.

### 타입 검사(게이트에 포함)
`tsc -p src/arachne/client/ts/tsconfig.json`(로더, 엄격) · `tsc -p src/arachne/ui/ts/tsconfig.json`(UI 칸 정의, 엄격)
· `tsconfig.app.json`(UI 앱, 기본 검사 + 출력). 인라인 핸들러 이름(`onclick="makeOp()"`)은 tsc 가 못 보므로
`ui/ts/handlers.test.ts` 가 배포 스크립트의 전역 함수와 맞춘다.

---

## 4. 서버 기동

`.env` 또는 환경변수로 설정(`docs/specs/05_config.md`). 핵심: `DB_URL`·`TARGETS`·`ALLOW_ORIGINS`.

```bash
export DB_URL="sqlite:////tmp/arachne.db"
export ALLOW_ORIGINS='["*"]'
# TARGETS: 화이트리스트 + v2 collect 발행 설정. collect.selector/fields 가 커맨드로 발행됨.
export TARGETS='{"example.com": {"version":1,"script":"return {}","actions":[],
  "collect":{"selector":"h1","fields":["text"]}}}'

uv run uvicorn arachne.main:app --app-dir src --host 127.0.0.1 --port 8137 --log-level info
```

**옵션 PostgreSQL:** `uv sync --extra postgres`(asyncpg 설치) 후 `DB_URL=postgresql://user:pass@host:5432/dbname`
로 지정하면 자동 분기(`specs/30`). SQLite와 동일 인터페이스라 코드 변경 불필요.

**옵션 MCP 서버(에이전트 제어, `specs/18`):** `uv sync --extra mcp`(mcp SDK 설치) 후
`ENABLE_MCP=1`로 기동하면 같은 프로세스·같은 포트의 `/mcp`에서 MCP 도구(list_sessions·list_recipes·
run_recipe·get_result·connect·action·disconnect)가 노출된다(`action` 의 `observe` 로 페이지 구조·셀렉터 후보 조회). 기본 OFF(에이전트 제어 표면은
노출 자체를 최소화). **제어할 수 있는 사이트 호스트는 `MCP_HOST_ALLOWLIST`(쉼표 구분)** — 기본은
내 컴퓨터 주소(`localhost,127.0.0.1,::1`)만이라 튜토리얼 샘플 상점은 바로 되고, 공개 사이트는 여기에 적어야
에이전트가 제어한다(예: `MCP_HOST_ALLOWLIST=localhost,127.0.0.1,::1,shop.example.com`). 빈 값이면 전부 거부.
`connect` 는 그 탭이 마지막으로 수집을 보낸 주소의 호스트로 묶이고(목록 밖이면 connect 에서 바로 거부),
동작·`run_recipe` 마다 이 목록을 검사한다. `run_recipe` 는 저장된 탐색 단계 뒤에 저장된 추출을 붙여 실행한다.
`list_recipes` 는 `site_id` 없이 부르면 전체 목록(각 행에 `host`)을 준다. `arachne info` 가 현재 허용 목록을 보여 준다.
```bash
uv sync --extra mcp
ENABLE_MCP=1 uv run uvicorn arachne.main:app --app-dir src --port 8137
# 다른 터미널에서 mcp SDK 클라이언트로 접속: http://127.0.0.1:8137/mcp
```
- `/health` 200, lifespan이 DB 초기화 → **기동 자동 복구**(`received` 정체분 → `stored`) →
  백그라운드 워커 기동 순으로 수행.
- 기동 시 콘솔에 `🔑 Arachne WebUI: …/ui?token=<토큰>` 배너 출력(자동 인증 진입점).
- **관리 UI 끄기(헤드리스):** `ENABLE_UI=0` 또는 `arachne serve --no-ui` — `/ui` 가 404 가 되고 서버는 API·MCP 만
  준다(에이전트·스크립트 전용 운영). 기능·데이터는 그대로, 기동 배너는 관리 토큰만 출력. `/status` 의 `ui_enabled`
  로 확인. 튜토리얼 샘플 상점(`/tutorial/shop.html`)은 UI 와 무관하게 남는다(에이전트 연습 대상).
- 종료는 **해당 PID만** kill(다른 프로세스 오인 종료 금지).

---

## 5. 한 사이클 라이브 스모크 (curl)

서버가 `127.0.0.1:8137`에 떠 있다고 가정. v2 전체 흐름을 셸에서 검증한다.

> 인증이 기본 ON이므로 **관리 호출(`/agent/operators` 등)엔 토큰이 필요**하다. 로컬 스모크는
> 둘 중 하나: ⒜ 기동 시 `ADMIN_TOKEN=smoke-tok …`로 띄우고 아래처럼 헤더 첨부, 또는
> ⒝ 로컬 전용이면 `ARACHNE_DISABLE_AUTH=1 …`로 띄워 토큰 생략. (데이터 평면은 무인증.)

```bash
P=8137; B=http://127.0.0.1:$P
T="${ADMIN_TOKEN:-smoke-tok}"   # 기동 시 ADMIN_TOKEN과 동일하게

# 1) operator 발급(개인 북마크릿 주체 토큰) — 관리 가드라 토큰 첨부
OP=$(curl -s -X POST $B/agent/operators -H 'Content-Type: application/json' \
      -H "X-Admin-Token: $T" \
      -d '{"label":"smoke"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["op_id"])')

# 2) 인터프리터 서빙 — 북마크릿은 이것만 로드(불변). op는 클라가 src에서 파싱(본문 미주입).
curl -s "$B/agent/loader.v2.js?op=$OP" -w '\nHTTP=%{http_code} %{content_type}\n' | tail -1

# 3) 서버가 검증된 커맨드 시퀀스 발행(_aaq.push). 미등록 타깃은 빈 프로그램(화이트리스트).
curl -s "$B/agent/commands.js?op=$OP&target=example.com"
curl -s "$B/agent/commands.js?op=$OP&target=evil.com"     # → 커맨드 없음

# 4) 수집 적재(무손실: 202 후 워커가 stored 전이)
curl -s -X PUT $B/api/v1/collect -H 'Content-Type: application/json' -d "{
  \"task_id\":\"t_smoke_1\",\"stage\":\"script\",\"target\":\"example.com\",
  \"collected_at\":\"2026-06-04T00:00:00+00:00\",
  \"payload\":{\"items\":[{\"field\":\"text\",\"value\":\"안녕\"}]},
  \"client_meta\":{\"url\":\"https://example.com/\",\"ua\":\"smoke\"},
  \"op_id\":\"$OP\",\"client_id\":\"c_smoke\",\"sig\":null}" -w '\nHTTP=%{http_code}\n'

# 5) 동기화 — CORS-free JSONP date-delta pull(site_id별). cb는 화이트리스트로 새니타이즈.
curl -s "$B/api/v1/sync.js?op=$OP&cb=myCb"

# 6) 카운터 확인 (관리 API — 인증 ON이면 토큰 필요)
curl -s $B/status     # → received·stored 증가, queue_dropped, version(=VERSION 파일)
# 관리 엔드포인트 예: 토큰 헤더 또는 ?token= 첨부
curl -s $B/agent/operators -H "X-Admin-Token: $T"
```

**정상 기대치:** loader.v2.js HTTP 200(op 미주입) · commands.js에 `collect` 발행 · evil.com 빈 프로그램 · PUT 202 · sync.js `myCb({... "site_id":"s_…", "delta":[…] …})` · `/status` `stored` 증가·`queue_dropped` 0.

> 참고: `/status`·`/health`·데이터 평면(`/agent/poll.js`·`/api/v1/*.json`·`PUT /collect`)은
> 무인증. `/agent/operators`·`/agent/targets`·`/admin/*`·`/api/v1/collections` 등 관리면은
> 토큰 필요(기본 ON). 자동 생성 토큰은 기동 콘솔 배너에서 확인.

---

## 6. 실브라우저로 북마크릿 흉내 (수동)

자동 검증은 `tests/e2e/test_e2e_v2.py`가 한다. 손으로 보고 싶으면:

1. 위 4절로 서버 기동, `TARGETS`에 대상 호스트 + `collect` 설정 등록.
2. 대상 페이지를 브라우저로 연다.
3. 주소창/콘솔에서 인터프리터만 주입(북마크릿 동작 모사):
   ```js
   var s=document.createElement('script');
   s.src='http://127.0.0.1:8137/agent/loader.v2.js?op=<발급받은 op>';
   document.body.appendChild(s);
   ```
4. 이후는 **서버가 제어**: 인터프리터가 `commands.js`를 자가 로드 → `collect` 실행 → 결과를
   `/api/v1/collect.json` 비콘으로 적재. `/status`·DB로 확인.

> 핵심: 북마크릿/주입 코드는 **영원히 그대로**. 수집 로직 변경은 서버의 `loader.v2.js`·`TARGETS`만 바꾸면 모든 클라가 다음 로드 때 반영된다.

---

## 7. 트러블슈팅

| 증상 | 원인·조치 |
|---|---|
| `loader.v2.js` 503 | 미빌드. `bash scripts/build_client.sh` 실행(산출물 체크인). |
| `commands.js`가 빈 프로그램 | 타깃 미등록 또는 `TARGETS[host].collect` 없음. `TARGETS` 확인. |
| E2E 멈춤/실패 | `uv run playwright install chromium` 했는지, 포트 충돌 여부. |
| `mypy`/`ruff` 실패 | 게이트가 잡는다. 출력의 파일·라인 수정 후 재실행. |
| tsc 컴파일 실패 | Pydantic 커맨드와 인터프리터 drift. `commands.d.ts` 재생성 후 `loader.ts` 정합. |
| 디스크 ENOSPC | `df -h /` 확인. `/tmp`의 재생성 가능한 캐시부터 정리. |
| 멈춘 서버 종료 | `ps`로 **정확한 PID** 찾아 그것만 `kill`. 패턴 일괄 kill 금지. |

---

## 8. 참조
- 전체 구조·결정: `docs/00_ARCHITECTURE.md`
- v2 커맨드 계약: `docs/specs/16_commands.md`
- 테스트 정책: `docs/specs/07_testing.md` · 크기·예산 규격: `docs/TESTING.md` · E2E 시나리오: `tests/e2e`·`tests/integration`
- 변경 이력: `CHANGELOG.md`
