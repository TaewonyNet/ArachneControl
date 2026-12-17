# Changelog

이 프로젝트의 주요 변경 사항을 기록합니다.
형식은 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/)를 따르며,
버전은 [유의적 버전(SemVer)](https://semver.org/lang/ko/) `MAJOR.MINOR.PATCH`를 사용합니다.
- **MAJOR**: 비호환(breaking) 변경 · **MINOR**: 하위호환 기능 추가 · **PATCH**: 하위호환 버그 수정.

## [Unreleased]

## [1.4.1] - 2026-12-17

### Fixed
- Windows 콘솔(cp1252)에서 `arachne info` 가 한글을 출력하다 `UnicodeEncodeError` 로 죽던 것 → CLI 가 시작할 때
  표준 출력·오류를 UTF-8(`errors="replace"`)로 다시 설정. v1.4.0 을 Windows 에 설치했다면 이 버전으로 올린다.

### CI
- `astral-sh/setup-uv` 를 실제 릴리스 태그(v10.4.2)로 고정, gate 러너를 `ubuntu-24.04` 로 고정(Playwright 크로미움 지원).
- 설치 스모크 스크립트도 Windows 에서 UTF-8 로 출력.

## [1.4.0] - 2026-12-16

### Fixed — 실사용 QA(UI·MCP·iframe)에서 나온 것
- **MCP 가 튜토리얼 3부에서 막히던 문제.** `connect` 가 탭의 호스트(localhost)로 묶이는데 허용 목록이 코드에
  빈 값으로 고정돼 있고 바꿀 방법이 없어, 데이터를 한 번이라도 저장한 탭은 observe·click·extract·`run_recipe`
  가 전부 `host 비허용` 이었다. 설정 `MCP_HOST_ALLOWLIST`(쉼표 구분, 기본 `localhost,127.0.0.1,::1`)를 추가 —
  공개 사이트는 여전히 적어야 열리고, 빈 값이면 전부 거부. `arachne info` 가 현재 값을 보여 준다.
- MCP `run_recipe` 가 저장된 추출 단계를 빼고 실행하던 것(오류 없이 아무것도 수집 안 됨) → UI 불러오기처럼
  탐색 단계 뒤에 추출을 붙여 실행. 허용 안 된 호스트는 첫 동작이 아니라 `connect` 에서 바로 거부(고칠 설정 이름 포함).
- MCP `action`·`run_recipe` 가 `frame_extract`/`frame_tour` 의 서버측 same-origin 검사(HTTP 경로에만 있던 것)를
  건너뛰던 것 → 같은 판정(`domain.actions.frame_origin_violation`)을 공유해 다른 출처 대상을 거부.
- 관리 화면이 없는 탭이 느린 폴링(20초) 사이마다 '연결 끊김'으로 깜빡이던 것(연결 판정 창도 20초) →
  판정 창 30초. 에이전트의 `list_sessions` 가 빈 목록을 보던 원인.
- `processed_at` 이 저장 전(`received`) 행에도 찍히던 것 → `stored` 때만 기록.
- `TARGETS` 가 깨진 JSON 이거나 객체가 아니면 경고 없이 비던 것 → 경고 로그를 남긴다.
- 청크(GET 비콘) 경로의 `fetch_image` 결과에 `size` 가 빠지던 것 → 단일 업로드와 같은 모양.
- MCP `list_recipes` 의 `site_id` 를 선택으로 — 에이전트가 site_id 를 알아낼 도구가 없었다. 생략하면 전체(행마다 `host`).
- `frame_extract`/`frame_tour` 가 404 페이지를 `ok:true, count:0` 으로 알리던 것 → `ok:false, error:"http_404"`.
  `frame_tour` 전체 `ok` 는 한 페이지라도 성공했을 때만 true.
- 튜토리얼 상점의 상품 링크(`item/<id>`)가 없는 페이지(404)였다 → 상세 페이지 `/tutorial/item/{id}` 추가
  (상품 데이터는 shop.html 배열 하나에서 읽음). 목록→상세 iframe 흐름을 샘플로 연습할 수 있다.
- `arachne info --port` — 다른 포트로 띄운 서버의 주소를 맞게 보여 준다.

### Added
- **`type` 액션**: input/textarea/contenteditable에 텍스트 입력(변형). `submit:true`면 Enter 키
  이벤트 추가 디스패치(채팅형 UI 전송 트리거). 텍스트는 값으로만 주입 — `script`/`eval` 노출 없음.
- **`read_clipboard` 액션(실험적)**: `navigator.clipboard.readText()` 결과 회신. `?requestClipboard=1`
  opt-in + 클립보드 권한 사전승인 + 호출 시점 탭 포커스 필요(둘 다 브라우저가 강제, 자동화 우회 불가).
- **`fetch_image` 액션(실험적)**: 로그인 세션에 묶인 바이너리(이미지 한정 아님)를 로더가 쿠키
  포함 fetch → `<img src>` GET 비콘으로 청크 분할 업로드(`GET /api/v1/blob-chunk.json`,
  `BlobStore.add_chunk` 재조립) → 운영자가 `GET /agent/blob/{id}`(admin 인증)로 회수. `last: bool`
  옵션으로 매칭 요소 중 마지막(문서 순서)을 대상 지정 가능.
- **CSP 우회형 인라인 북마크릿(실험적, `D-csp-script-src`)**: 대상 사이트 `script-src`가 외부
  `<script>` 로딩을 막을 때, 로더 전체(`loader.v2.iife.js`)를 북마크릿 본문에 직접 실행해 로더
  기동만은 우회. 연결 실패 시 4초 뒤 `alert()` 워치독(로더 미기동) + 화면 배너
  `#__arachne_connfail`(로더는 떴으나 폴링 채널까지 막힘, 재연결 시 자동 정리). `POST /agent/operators`
  응답에 `bookmarklet_inline` 필드 추가.
- **관리 WebUI**: 북마크릿 탭에 "활용 가이드" 카드(일반형/CSP 우회형 사용법) + CSP 우회형 북마크릿
  버튼/컬럼. 교정 탭에 `fetch_image` 결과용 "바이너리 업로드 결과" 패널(blob_id·content-type·
  크기·다운로드 링크·이미지면 인라인 미리보기).
- `docs/specs/23_extension_bridge.md` — 브라우저 확장 기반 통신 채널 계획 문서(미구현, CSP 잔여
  문제의 완전한 해법 설계).

### Fixed
- `BlobStore.add_chunk` — 같은 `upload_id`에 `total`이 요청마다 다르게 오면(오류/변조) 재조립 시
  `KeyError`로 크래시하던 버그(`idx`를 최초 등록 `total` 기준으로 범위 검증하도록 수정).

### Changed
- `scripts/build_client.sh`/`scripts/verify.py` — `loader.v2.js`(ESM) 외에 `loader.v2.iife.js`
  (IIFE, 인라인 북마크릿용)도 빌드·신선도 검증.
- `/agent/loader.js`·`/agent/loader.v2.js` 응답에 `Cache-Control: no-store` 추가(재빌드 후 재클릭
  해도 구버전이 캐시돼 계속 로드되던 문제 해소).
- 교정 UI의 "이미지 업로드" 라벨을 "바이너리 업로드"로 정정(이미지 한정 아님 — `img` 요소의
  `src`만 있으면 어떤 바이너리든 가능).

### Added — 에이전트가 MCP 로 실제로 쓸 수 있게
- MCP `list_sessions` 도구: 지금 연결된 탭의 op·주소. 에이전트가 op 를 몰라도 시작할 수 있다
  (로더가 폴링 때 탭 주소(쿼리·해시 제외)를 알려 준다).
- `observe` 액션(읽기 전용): 반복 요소 묶음(목록 후보)·버튼·입력칸·제목을 셀렉터와 함께 돌려준다.
- MCP `action` 이 탭의 회신을 기다려 결과(`done`·`result`)를 바로 돌려준다(`wait_s`, 기본 10초·최대 30초).
  도구 설명에 액션별 spec 예시와 fields 의미를 적었다.
- `scripts/agent_eval.py`: 실제 에이전트(`claude -p`)로 샘플 상점의 상품 10개를 모으게 해 통과/턴/비용을
  보고한다(손으로 실행). 현재 sonnet 3/3 통과, 9턴·약 $0.15.

### Added — 한 줄 설치(프로그램 + MCP)
- **설치기 `install/arachne_setup.py`**(PEP 723, 표준 라이브러리만): `uv run <URL> setup` 한 명령으로
  `uv tool install 'arachne[mcp]'` → `~/.arachne/env`(관리 토큰 자동 생성, 0600/0700, 재실행 시 유지)
  → Claude Code 에 MCP 등록(`claude mcp add --transport http … --header "Authorization: Bearer …"`).
  `mcp --server URL`(원격 서버만 등록, 토큰은 화면 입력/`ARACHNE_TOKEN`), `status`, `uninstall [--purge]`.
  토큰 값은 어떤 출력에도 찍지 않는다.
- **`install/setup.sh` · `install/setup.ps1`**: uv 가 없으면 설치한 뒤 위 명령을 부르는 한 줄 진입점
  (`curl -fsSL …/setup.sh | bash`, `irm …/setup.ps1 | iex`). 설치기 주소는 https 만 허용.
- **`arachne` 콘솔 명령**: `arachne serve [--host] [--port]`, `arachne info`, `arachne --version`.
  설치본은 `~/.arachne/env`·`~/.arachne/arachne.db`(`ARACHNE_HOME`)를 쓴다.
- **mcp SDK 2.x 지원**(`MCPServer`) — 1.x(`FastMCP`)도 계속 지원. 정책 거부 사유가 `ToolError` 로
  클라이언트에 그대로 전달된다.
- **튜토리얼** `docs/tutorial/README.md` + 서버가 직접 제공하는 샘플 상점 `GET /tutorial/shop.html`(공개, 외부 리소스 없음, 가짜 데이터) —
  교정 화면은 주소가 비면 이 샘플을 다른 호스트명(127.0.0.1↔localhost)으로 연다.
  실제 조작으로 찍은 화면 포함.
- **교정 — 대상 연결 안내 + 📱 모바일 창**: 대상은 북마크바가 있는 **일반 탭**으로 연다(기존 팝업 창은
  북마크바가 없어 북마크릿을 누를 수 없었다). 연결 전엔 교정 카드에 연결 안내와 그 op 의 북마크릿 버튼을
  보여 준다. 연결 뒤 **📱 모바일 창으로**(`POST /agent/mobile`) → 대상 탭에 뜬 버튼 클릭 → 같은 출처
  모바일 크기 창(390×844 등)을 열어 로더를 넘겨 심고 원래 탭은 폴링을 멈춘다(`loader.ts` `mobile` 명령).
- CI `install` 잡: 윈도·맥·리눅스에서 설치 한 줄 → 설치본 기동 → MCP 401/200 스모크(`scripts/install_smoke.py`).

### Security
- **`/mcp` 무인증 노출 수정** — `ENABLE_MCP=1` 이면 토큰 없이 `connect/action/run_recipe` 를 부를 수
  있었다. 이제 관리 토큰(`Authorization: Bearer` 또는 `X-Admin-Token`, 쿼리 토큰은 불허)이 필요하다.
- **관리 UI 저장형 XSS 수정** — 공개 API(`/agent/register`·수집 비콘)로 들어온 `op_id`·`task_id`·`host`
  가 인라인 `onclick` 문자열에 따옴표 이스케이프 없이 들어가 관리 토큰을 탈취할 수 있었다. 핸들러
  인자를 `jsq()`(JSON 리터럴 + 속성 이스케이프)로 바꾸고 `esc()` 가 따옴표도 이스케이프한다. 공개 API의
  `op_id`·`client_id`·`task_id` 는 `[A-Za-z0-9_.:-]{1,128}` 만 허용(422).
- **블롭 다운로드 XSS 수정** — 업로드 측이 정한 `content-type`(`text/html`·`image/svg+xml` 등)을 그대로
  같은 출처에서 내주던 것을, 래스터 이미지만 inline·나머지는 첨부로 내리고 `nosniff` + `CSP: sandbox` 적용.
- **블롭 메모리 상한** — 무인증 청크 업로드의 미완 업로드 수(64)·업로드당 크기·전체 보관량(256MB) 상한,
  `POST /agent/blob` 은 `Content-Length` 로 본문을 읽기 전에 거절.
- sdist 는 명시 목록만 포함(로컬 `.claude/`·`.env` 혼입 방지), `.gitignore` 에 `.env`·`.claude/` 등 추가.

### Changed — 단위 테스트할 수 있게 나눔
- 로더의 DOM 액션(click·scroll·hover·wait·type·extract·observe)을 `client/ts/actions.ts` 로 분리 —
  문서·창·시간을 주입받아 검증값을 돌려준다. `bun test` 가 happy-dom 에 **실제 튜토리얼 상점**
  (`shop.html`)을 올려 observe → 더보기 → wait → extract 10개를 브라우저 없이 확인(GT-action-dom).
- JS 개발 의존성을 `package.json`/`bun.lock` 으로 고정(happy-dom·typescript, 배포물에는 안 들어감).
  게이트가 `bun install --frozen-lockfile` → `tsc`(로더 타입 검사, 새로 추가) → `bun test` 순으로 돈다.
- MCP Host 검사를 `adapters/mcp/host_gate.py` 순수 함수로, 액션 결과 대기를 `await_action_result` 로
  떼고 단위 테스트 추가(GT-mcp-unit — Host/Origin, 결과 대기, 연결 목록, 점유 TTL, agent_eval 채점).
- 튜토리얼 실주행 e2e(GT-tutorial-run, `tests/e2e/test_e2e_tutorial.py`): 문서 1·2부를 관리 화면과
  상점 탭에서 문서에 적힌 버튼대로 눌러 결과를 확인한다. `ARACHNE_TUTORIAL_SHOTS=docs/tutorial/img`
  로 돌리면 문서 그림도 이 테스트가 다시 찍는다.

### Changed — 기능과 화면 분리, 화면은 켜고 끌 수 있게
- 관리 UI 를 끌 수 있다: `ENABLE_UI=0` 또는 `arachne serve --no-ui` → `/ui` 404, 서버는 API·MCP 만(헤드리스).
  기능·데이터·튜토리얼 샘플은 그대로, `/status` 에 `ui_enabled`.
- 관리 UI 를 Python 문자열(`admin.py` 1,250줄)에서 `src/arachne/ui/`(index.html + `ts/schema.ts`·`app.ts` → tsc
  산출물 `schema.js`·`app.js`)로 분리. 게이트가 타입 검사·산출물 신선도·인라인 핸들러 이름을 검사한다.
- 레시피 재생을 서버 한 곳으로: `POST /agent/replay`(전 단계 검증 후 한 번에 투입, 하나라도 틀리면 아무것도 안
  넣음). UI 전체 재생과 MCP `run_recipe` 가 같은 `domain.actions.parse_steps` 를 쓴다 — 전에는 UI 가 단계를 0.7초
  간격으로 하나씩 보냈다.
- UI 의 액션 입력 칸 정의가 서버 Pydantic 모델에서 생성한 타입(`scripts/gen_ui_types.py` → `actions.gen.d.ts`)에
  묶였다 — 칸이 만드는 값이 서버 모델과 다르거나 액션이 빠지면 tsc 가 실패한다.

### Added — 데이터 내보내기
- 데이터 탭 **⬇ CSV / ⬇ JSON**: 수집을 상품 하나 = 한 줄인 표로 내려받는다(열: received_at·target·source + 수집
  필드). 사이트·op 필터, 엑셀용 BOM, 수식 주입 방지. API `GET /api/v1/collections/export`(관리 인증).
- 데이터 탭이 원본 JSON 대신 표(레코드 N개 · 필드)와 출처(사이트 등록 / 추출)를 보여 준다. 사이트 필터 추가.
- README 머리에 "쓰는 법 — 세 가지" 표.

### Added — extract 결과 저장
- 교정 재생·단계 테스트·MCP 로 실행한 `extract` 결과를 데이터 탭(collections)에 저장한다. 형태는 사이트 등록
  수집과 같다(`payload.items`, `source: "extract"`). 전에는 화면 미리보기(40값)로만 보이고 사라졌다.
  로더가 결과와 함께 페이지 주소·탭 id 를 보내고, 한 번에 보내는 값은 200개까지.

### Security — 보안 점검 남은 항목
- rate-limit 우회: `?op=` 를 요청마다 바꾸면 매번 새 버킷이라 상한이 무의미했다. 같은 IP 의 op 트래픽 전체에
  상한(op 상한 × 5)을 더하고, 터널·로컬 프록시 뒤 실제 IP 는 루프백 peer 일 때만 `CF-Connecting-IP`·
  `X-Forwarded-For` 로 읽는다.
- 수집 기록 덮어쓰기: 같은 (task_id, stage) 로 다른 op 가 제출하면 기존 기록의 내용과 op 를 바꿔 버렸다.
  이제 op 가 같을 때만 갱신(SQLite·Postgres).
- `sync.js` 사이트 간 유출: op 의 모든 사이트 데이터를 돌려줘, 로더가 이를 지금 페이지의 localStorage
  (그 사이트 JS 가 읽을 수 있음)에 쌓았다. 이제 `target`(요청 페이지 호스트) 필수, 그 사이트(별칭 포함) 것만.
- 관리 토큰이 주소(`?token=`)로 나가 접근 로그·브라우저 기록에 남던 것: WebUI 는 `X-Admin-Token` 헤더로만
  보내고, 바이너리 다운로드·미리보기는 헤더로 받아 object URL 로 보여 준다.

### Changed — 테스트 규격(docs/TESTING.md)
- 크기(small/medium/large)를 디렉터리로 자동 마킹, `--strict-markers`. 빠른 확인 `pytest -m small`.
- 겹치던 테스트 정리: 브라우저를 안 쓰던 e2e 10개(health·operators·payload·loader 서빙·commands.js·
  브라우저 안 랭킹 스크립트·토큰 401·모바일 창 크기 검증)를 지우거나 integration 으로 내림, script 거부·결과 대기 중복 3개 제거.
  e2e 35 → 25, 확인 범위는 그대로.
- 게이트에 large 테스트 예산(≤25, live 제외) 검사 추가.
- 게이트 pytest 를 파일 단위 병렬(pytest-xdist `-n auto --dist loadfile`)로 — 110초 → 약 30초.
- 자리가 틀린 테스트 정리: DB 를 쓰던 `unit/test_store.py`·앱을 띄우던 터널 테스트 5개를 integration 으로,
  완전히 같은 터널 종료 테스트 1개 삭제.

### Fixed — MCP
- 교정 **전체 재생**이 단계를 차례로 실행하지 않던 문제. 로더 폴링(2초) 한 번에 click·wait·extract 가
  같이 오면 셋이 동시에 돌아, extract 가 더보기 로딩 전 5개만 보거나 늦게 끝난 wait 결과가 extract
  결과를 덮었다(타이밍에 따라 통과·실패). 로더가 받은 액션을 순서대로 하나씩 실행하고, 앞 결과가 서버에
  도착한 뒤에 다음 액션을 시작한다(결과 비콘이 동시에 나가면 서버에 순서가 뒤바뀌어 도착했다).
- https(터널·`PUBLIC_URL`)로 연 `/mcp` 가 `421 Invalid Host header` 로 전부 거부되던 문제. Host/Origin
  검사를 게이트가 요청마다 localhost·`PUBLIC_URL`·현재 터널 주소 기준으로 한다.
- MCP 로 connect 한 뒤 10초가 지나면 로더가 20초 간격 폴링으로 느려져, 에이전트 액션이 최대 20초 늦게
  실행되던 문제(v1.0.0 부터). MCP 가 점유한 op 는 관리자 있음으로 본다.
- rate-limit 거부 메시지에 필요한 간격(1.5초)을 적는다.

### Fixed
- MCP `action` 첫 호출이 갓 부팅한 호스트(uptime < 최소 간격, 예: CI 러너)에서 rate-limit 으로 거부되던
  버그(`last_action_at` 초기값 `0.0` 과 `time.monotonic()` 비교).
- CI 빌드 신선도 실패 — bun 버전 미고정으로 CI(1.4.x)와 체크인 산출물(1.3.14)이 어긋남. `.bun-version` 으로 고정.
- 설치본(wheel)에서 `/status`·`/metrics` 버전이 `unknown` 이던 문제 — 패키지 메타데이터로 폴백.
- `PUBLIC_URL`(리버스 프록시) 뒤에서 `/mcp` 가 SDK DNS-rebinding 검사로 전부 거부되던 문제 — 그 호스트를 허용.
- 교정 화면: 🎯 픽으로 칸을 채운 뒤에도 대상 페이지의 픽 모드가 켜진 채 남아, 이후 **테스트·전체 재생의
  click 단계를 픽이 가로채 실제로 눌리지 않던** 버그 — 캡처 직후와 테스트·재생 직전에 픽 모드를 끈다.
- 기동 배너가 `ARACHNE_PORT` 를 무시하고 `:8000` 을 출력하던 문제.

### Changed
- CI: 액션 최신 메이저(checkout v7·setup-uv v10·gitleaks v3, node24), `permissions: contents: read`,
  Python 3.10 + 3.13 매트릭스.
- 개발 의존성 `scrapling[fetchers]`(미사용, 스텔스 크롤링 도구 동반) → `playwright`. `mcp` extra 는 `>=1.28,<3`.
- 휠에서 클라이언트 TS 원본·테스트 제외. 미사용 `_CommandParser` 제거.

## [1.3.0] - 2026-07-14

**교정 스텝 빌더 UX 표준화** — "클릭 이동 입력이 너무 불편함"이라는 UX 검토 피드백에서 도출한
로드맵(Phase 0~3)을 전부 구현. `/ui` 교정 탭의 액션 폼·피킹 흐름을 재설계.

### Added
- **`ACTION_SCHEMA`(단일 소스)**: 액션별 필드 정의(라벨·타입·필수 여부)와 `toPayload`/
  `fromPayload` 왕복 변환을 한 객체에 통합. 이전엔 `stepFormSpec()`(폼 렌더링)·`buildStep()`
  (payload 생성)·`stepToForm()`(기존 값 복원) 세 함수가 액션별로 각자 분기해 arg/arg2/arg3/
  arg4라는 포지셔널 필드의 의미가 액션마다 달랐다(같은 칸이 extract에선 "필드", scroll에선
  "픽셀", wait에선 "밀리초").
- **타입별 입력 위젯**: enum→세그먼트 컨트롤(scroll의 "끝까지/셀렉터/픽셀", wait의 "요소/
  시간"처럼 텍스트로만 설명되던 "또는" 분기를 클릭 선택으로 대체), tags→칩 입력(추출 필드),
  urllist→줄바꿈 textarea(frame_tour의 다중 URL), selector→인라인 "🎯 픽" 버튼 내장.
- **인라인 편집**: 단계 행을 클릭하면 그 자리에서 펼쳐져 편집(기존엔 상단 "추가"용 폼을
  "수정" 모드로 재사용해 시선이 위아래로 이동해야 했음).
- **드래그 재정렬 + 복제**: 단계 행 드래그로 순서 변경(↑/↓ 버튼도 유지), "⎘" 버튼으로 단계 복제.
- **빠른 시작 프리셋**: "스크롤 후 추출", "더보기 클릭 후 추출", "iframe 상세 추출" 3종 —
  자주 쓰는 조합을 빈 셀렉터 스켈레톤으로 즉시 삽입.
- **픽 후 자동 포커스 복귀**: "창 열기"로 연 대상 창에서 요소를 클릭하면 `window.opener.focus()`
  로 관리자 창에 자동 복귀(가능한 경우) + 캡처된 셀렉터가 무장된 필드에 즉시 채워짐 + 토스트
  확인. 대상 창은 이름 있는 창으로 열려 화면 오른쪽에 나란히 배치되고 재사용된다("🔎 대상
  창 보기" 버튼으로 언제든 재포커스).
- **라이브 하이라이트 안내**: 추출 계열 단계를 테스트/재생하면 대상 페이지의 매칭 요소가
  이미 초록으로 표시되던 기존 동작(`markMatches`)에, "결과가 대상 페이지에 표시됨" 안내
  배너 + "확인하기"(대상 창 포커스) 버튼을 추가해 놓치지 않게 함.
- **교정 UI에 `frame_tour` 액션 추가**(기존엔 backend만 지원, UI 드롭다운에 없었음).

### Fixed
- "미입력" 경고가 `scroll by:800px`처럼 셀렉터가 필요 없는 정적 완결 액션에도 잘못 표시되던
  버그(정적 필수 필드만 검사하도록 수정).

### Changed
- `tests/client/ts/ui_steps.test.ts`(GT-uistep)를 `ACTION_SCHEMA` 추출·검증으로 재작성
  (구 `buildStep`/`stepFormSpec` 함수 제거에 따른 갱신, admin.py 실소스 추출 방식은 유지).
- `loader.ts`의 `onPick()`에 `window.opener.focus()` 안전 호출 추가(opener 없으면 무해한 no-op).

## [1.2.1] - 2026-07-13

**세그폴트 근본 수정** — 백그라운드 워커가 DB 작업 중일 때 취소되면 드물게 프로세스가
크래시하던(exit 139) 문제를 재현·확인 후 수정.

### Fixed
- **워커 취소-DB작업 경합 세그폴트(D-worker-safe-cancel)**: `background_queue_worker`/
  `background_retention_worker`가 `run_in_executor`로 sqlite 작업을 진행 중일 때 lifespan
  shutdown이 `Task.cancel()`을 호출하면, 이미 실행 중인 스레드는 멈추지 않은 채(파이썬
  `concurrent.futures`는 실행 중인 작업을 취소하지 못함) `get_db_session_ctx`의
  `finally: conn.close()`가 같은 sqlite3 커넥션을 다른 스레드가 여전히 쓰는 도중 실행돼
  (`check_same_thread=False`) C레벨 레이스로 세그폴트했다. `asyncio.shield()`로 감싸도
  `asyncio.Runner.close()`의 `_cancel_all_tasks()`가 루프의 모든 태스크를 무차별 취소해
  막지 못함을 실측으로 확인. 반복 PUT 직후 즉시 서버 종료 시나리오로 안정 재현(재현
  스크립트 기준 exit 139) 후, lifespan shutdown이 워커의 `asyncio.Event`(DB 작업 중 clear,
  큐 대기로 복귀 시 set)를 먼저 기다린 뒤에만 취소하도록 수정 — 800회 연속 재현 스크립트
  무크래시로 검증.
- 이에 따라 `tests/integration/test_metrics.py`의 방어적 `time.sleep(0.2)` 워크어라운드 제거
  (근본 원인이 수정돼 더 이상 필요 없음).

## [1.2.0] - 2026-07-13

**운영 성숙도 로드맵** — rate-limit·메트릭 export·데이터 보존정책·PostgreSQL(옵션)·MCP 서버
실등록(옵션). 모두 하위호환 기능 추가(기본값은 기존 동작과 동일하거나 더 안전한 쪽).

### Added
- **Rate-limit 미들웨어**(`adapters/rate_limit.py`): 전 엔드포인트 고정 윈도(60s) 상한(기본
  600/분, `RATE_LIMIT_PER_MINUTE`). 키 우선순위 `op` 쿼리파라미터 > client IP(cloudflared 등
  리버스 프록시 뒤에서 IP가 전부 동일해지는 문제 대비). 초과 시 429+`Retry-After`,
  `rate_limited` 카운터(`/status`).
- **`GET /metrics`**(Prometheus 텍스트 노출 형식, `api/v1/metrics.py`): 카운터 6종(published·
  received·stored·errors·queue_dropped·rate_limited) + `arachne_build_info` 게이지. 새
  의존성 없이 직접 구성.
- **데이터 보존정책**(`RETENTION_DAYS`, 기본 `0`=무제한): `N>0` 설정 시 `received_at` 기준 N일
  경과 수집 데이터를 기동 즉시+매일 자동 정리. 수동 트리거 `POST /admin/retention/purge`.
- **PostgreSQL 백엔드(옵션, `arachne[postgres]` extra)**: `adapters/store/postgres_repo.py` —
  `DB_URL=postgresql://...`면 자동 분기(`get_repo()`). SQLite와 동일 공개 메서드 시그니처를
  유니언 타입(`api/deps.py:CollectionRepo`)으로 mypy가 상시 검증. asyncpg 네이티브 async
  커넥션 풀링. `GT-store-pg`(`tests/integration/test_postgres_repo.py`)가 실 PostgreSQL로
  SQLite와 동일 계약을 재검증(설치·접속 불가 시 자동 skip).
- **MCP 서버 실등록(옵션, `arachne[mcp]` extra)**: `adapters/mcp/server.py` — mcp SDK
  `FastMCP`로 S0/S1 도구(list_recipes·run_recipe·get_result·connect·action·disconnect)를
  같은 프로세스·같은 포트의 `/mcp`에 streamable-http로 노출. `ENABLE_MCP`(기본 OFF) +
  mcp SDK 설치 여부를 요청 시점마다 동적으로 재확인(`GT-mcp-server`가 실 mcp 클라이언트로
  프로토콜 왕복 검증).
- **MCP `connect` host 자동 강제**(`connect(op, repo=repo)`): host 인자를 생략해도 op의 최근
  `client_meta.url`에서 hostname을 자동 유도해 allowlist를 바인딩 — 호출자가 host를 깜빡해도
  무방비로 뚫리지 않음.

### Changed
- `scripts/verify.py` 정밀도 개선: `check_endpoint_auth`가 이제 GET도 스캔(admin 전용 GET에서
  `require_admin` 누락 적발), `pytest.raises` 정확 매칭(이름에 우연히 "raises"가 들어간 무관
  컨텍스트매니저 오판정 제거), 신설 `check_no_asgitransport_stored_fakegreen`이 lifespan
  미기동 상태의 `status=="stored"` 가짜green 패턴을 정적으로 적발(D1 함정, `specs/07`).

### Security
- 개방 읽기 채널(`/api/v1/*.json`·`sync.js`)의 보안모델을 명문화: `require_admin`을 걸지 않는
  것은 의도된 설계(자기 제출 확인·클라 동기화 정상 흐름 보존)이며, op_id(96bit)·task_id
  (122bit) 엔트로피 + 신규 rate-limit로 defense-in-depth(`specs/08 §7`).

## [1.1.0] - 2026-07-12

**iframe 기반 페이지 제어 추출** — 목록→상세 이동형 사이트를 최상위 내비게이션 없이 순회 수집.

### Added
- **`frame_extract` 액션**: 같은 출처 상세 URL을 **숨김 iframe**으로 로드해 그 안에서 추출하고 iframe만 제거(terminal). 최상위 문서가 이동하지 않아 **로더/교정 세션이 끊기지 않는다**(`click` 실제 내비게이션이 로더를 언로드해 세션이 끊기던 문제 해소). cross-origin은 클라이언트 즉시 거부 + 서버 same-origin 방어(op의 최근 client_meta.url origin과 비교, 클라 우회 대비). (`docs/specs/22_frame_extract.md`)
- **`frame_tour` 액션**: 같은 출처 상세 URL 여러 개를 **전면(전체화면) iframe 하나**로 차례로 이동하며 각각 추출(frame_extract의 가시적 다중페이지 순회판). 사용자는 iframe이 화면 전체를 덮은 채 각 상세가 넘어가는 것을 본다. 최상위 문서 불변 → 세션 비단절. 실측: 실 m.news.nate.com 최신뉴스 상위 10개를 북마크릿 1회로 전면 순회하며 본문 획득(10/10, 순회 후 connected=true).
- WebUI 교정 탭에 `🪟 iframe 추출` 액션 옵션(url·셀렉터·필드·대기ms 입력).

### Changed
- `extractItems`(클라 추출 유틸)에 `root` 파라미터 추가 — iframe의 `contentDocument`를 추출 대상으로 지정(동일 추출 로직 재사용, 신규 로직 아님).

### Security
- frame_extract/frame_tour의 same-origin 강제를 **클라이언트+서버 이중 검증**. iframe append 시 about:blank 초기 로드로 발화하는 onload를 무시(실제 src 문서만 추출).

## [1.0.0] - 2026-06-21

첫 안정 공개 릴리스 — **공개 API 안정화 선언**(SemVer 시작).
브라우저 세션 기반 동적 제어형 데이터 수집 시스템: 서버가 클라이언트(브라우저)를 원격 통제하는
명령-수행-보고(Command-Execute-Report) 패턴. Zero-Footprint · Dynamic Control · Decoupled Expansion.

### Added
- **v2 커맨드 인터프리터**: 서버가 클라를 타입 커맨드로 통일 제어(북마크릿 불변·서버만 갱신). 단일 소스 Pydantic → `commands.d.ts` 순수 파이썬 codegen(ES2017, Node 무의존).
- **라이브 교정 콘솔**: 타입 액션 시퀀스(click·drag·scroll·hover·wait·swipe·extract) → 추출 레시피. 행위 검증(DOM 변화)으로 액션 성공 확인. `script` eval 금지(화이트리스트 경계).
- **MCP 에이전트 제어**: 라이브 파이프를 MCP 도구로 노출. host allowlist(기본 거부)·동시성 상한·rate-limit·op TTL을 코드 상수+게이트로 강제. 봇 회피·대량 스크래핑은 비목표.
- **식별자 3종**(op_id·client_id·task_id): 도메인 넘는 통합·세션·사이클 매개. 핑거프린팅 미사용(GA식 익명 랜덤).
- **무손실 적재**: write-ahead(동기 커밋 후 202) + `(task_id, stage)` 멱등 + 큐 워커 `received→stored` 전이. **기동 시 자동 복구**(재시작 정체분 무인개입 stored 전이).
- **공개 URL 터널 토글**: `ENABLE_TUNNEL=1` 명시 opt-in으로 cloudflared 임시 quick tunnel(기본 OFF=로컬 전용). `PUBLIC_URL`(정적)·`DISABLE_TUNNEL`(kill-switch). 임시용이며 정상 서비스는 고정 HTTPS·인바운드 필요.
- **WebUI**(`/ui`): 현황·북마크릿·교정·사이트·데이터·로그 탭(코드·curl 불필요).
- **저장소**: 기본 SQLite(WAL·`busy_timeout`) + 옵션 PostgreSQL(동일 인터페이스). 옵저버빌리티 카운터(published·received·stored·errors·queue_dropped).

### Security
- **관리 인증 secure-by-default**: 기본 ON(Jupyter식 자동 토큰·콘솔 출력), fail-open 폐기. timing-safe 비교, 토큰 비유출(`/admin/logs` 미노출). 면제는 `/ui` 셸만.
- **클라 실행 경계**: `script` 커맨드(서버 응답 eval) 기본 비활성(`?allowScript=1` opt-in), `beacon` 송출 대상을 서버 오리진으로 제한, `loader.js?op=` 반사형 인젝션 차단.
- **MCP 가드 누적**: `run_recipe` 발행 시점 step 재검증·시퀀스 상한·정규화 발행·동시성 좀비 슬롯 청소.
- HMAC/`sig` 死코드 제거, CORS `allow_credentials=False`. 실타겟 수집은 `@pytest.mark.live` 수동 승인(robots/ToS는 운영자 책임).

### Notes
- 완료 게이트 `scripts/verify.py`(pytest·ruff·mypy·bun·보안 AST). 라이선스 MIT.
- 1차 목표는 내부·소규모 단일 노드. 단일 프로세스(인메모리 세션/큐) 한계는 의도된 경계이며 수평 확장은 인터페이스 교체로(`docs/specs/19_deployment_scaling.md`).

[1.4.1]: https://github.com/TaewonyNet/ArachneControl/releases/tag/v1.4.1
[1.4.0]: https://github.com/TaewonyNet/ArachneControl/releases/tag/v1.4.0
[1.3.0]: https://github.com/TaewonyNet/ArachneControl/releases/tag/v1.3.0
[1.2.1]: https://github.com/TaewonyNet/ArachneControl/releases/tag/v1.2.1
[1.2.0]: https://github.com/TaewonyNet/ArachneControl/releases/tag/v1.2.0
[1.1.0]: https://github.com/TaewonyNet/ArachneControl/releases/tag/v1.1.0
[1.0.0]: https://github.com/TaewonyNet/ArachneControl/releases/tag/v1.0.0
