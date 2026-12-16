# 18. MCP Agent Control — 에이전트 제어 수집 도구 (Phase 6)

**책임:** `specs/17`의 라이브 교정 파이프(타입 액션 → 서버 제어 → 결과 회수)를 **MCP 도구
표면**으로 노출해, 에이전트가 정당한 범위에서 사이트 제어형 수집을 수행하게 한다.
**해소:** "에이전트가 사이트를 직접 제어해 수집" 요구를, **남용 방지 가드레일을 코드·게이트에
박은 채** 단계적으로 연다.

> `specs/16`(타입 커맨드)·`specs/17`(라이브 교정) 위에 올라간다. 새 제어 어휘를 만들지 않고
> 기존 `ALLOWED_ACTIONS`·교정 세션·op 베어러를 **그대로 재사용**한다. (`D-mcp`)

> ✅ **구현 상태(v1.2.0~):** S0+S1 도구 표면 7종(`list_sessions`·`list_recipes`·`run_recipe`·`get_result`·`connect`·
> `action`·`disconnect`)이 **실제 MCP 서버로 노출**됐다(`adapters/mcp/server.py`, mcp SDK
> `FastMCP`). `main.py`가 `/mcp`에 마운트하고 `ENABLE_MCP=1`(기본 OFF) + `arachne[mcp]`
> extra(mcp SDK) 설치 시에만 응답, 그 외엔 404(§2.1 참조). 관리 토큰(헤더) 필수, Host/Origin 검사(421). S2(`plan`·`save_recipe`)는
> **아직 미구현**(향후 과제, 사람 승인 게이트가 실제 구현체보다 우선 확정돼야 함).

---

## 0. 경계 선언 (Non-goals — 먼저 못 박는다)

이 스펙은 **봇 감지 회피·대규모 스크래핑·ToS 위반 자동화를 목표로 하지 않는다.**

- **기술적 사실:** 진짜 세션을 써도 자동화는 탐지된다(행동 타이밍·핑거프린트·**볼륨**).
  "사실상 모든 회피 가능"은 과신이며, 본 스펙은 그 방향으로 **최적화하지 않는다.**
- **원칙 정합:** Zero-Footprint · robots/ToS 존중 · 내부 소규모(`D-법무유보`·`D-nate-legal`).
  탐지 회피를 *위한* 기능(랜덤 핑거프린트 위조·세션 풀 로테이션·우회 프록시)은 **범위 밖**.
- **정당 범위:** 권한 있는 타겟 · 본인/지정 세션 · host allowlist · 동시성 상한 · rate-limit.

> 이 §0은 게이트가 강제하는 항목들(§4)의 *근거*다. 가드레일은 주석이 아니라 코드 상수·검증으로 존재한다.

## 1. 스코프 단계 (점진 개방 — S0부터)

| 스코프 | 무엇 | 강제 가드레일(누적) | 권장 |
|---|---|---|---|
| **S0 읽기전용** | 저장된 레시피 실행 + 결과 회수. 액션 *생성 불가* | host allowlist · op 베어러 | ★★★ **여기서 시작** |
| **S1 단발 액션** | 화이트리스트 액션 1건씩 제어(교정 세션=제어 토큰) | + 동시성 상한 · action rate-limit · op TTL | ★★ (가드 박은 뒤) |
| **S2 레시피 합성** | 에이전트가 시퀀스 조립·시험. 저장은 **사람 승인** | + 사람 승인 게이트 · 시퀀스 길이 상한 | ★ (선택, 내부 신뢰) |
| **S3 다중 op 팬아웃** | 한 에이전트가 여러 op 동시 제어 | — | ✗ **금지(설계 차단)** |

- **S3는 구현하지 않는다.** 전역 동시성 상한(`MCP_MAX_CONCURRENT`)이 팬아웃을 구조적으로 차단한다.
- 단계 승격은 **앞 단계 게이트 green 확인 후**에만(ASDD). S0 파이프·게이트를 먼저 굳힌다.

## 2. MCP 도구 표면 (기존 파이프 1:1 래핑)

| MCP tool | 스코프 | 내부 파이프(`specs/17`) | 비고 |
|---|---|---|---|
| `arachne.list_sessions()` | S0 | `SESSIONS.connected_sessions()` | 지금 연결된 탭(op·주소·`held_by_mcp`) — 에이전트가 op 를 찾는 길 |
| `arachne.list_recipes(site_id?)` | S0 | `GET /agent/recipes?site_id=` | 사람이 만든 레시피 목록. `site_id` 생략 시 전부(각 행에 host) |
| `arachne.run_recipe(op, recipe_id)` | S0 | recipe `steps` + 저장된 `extract`(있으면 끝에 붙임) → `parse_steps` → 순차 발행 | 액션 생성 없음. `POST /agent/replay`와 같은 검증 |
| `arachne.get_result(op)` | S0 | `GET /api/v1/action-result.json` / `status` | last_extract 회수 |
| `arachne.connect(op, host?)` | S1 | `GET /agent/session` (mark_admin) | 교정 세션 점유 = 제어 토큰. host(생략 시 op의 최근 페이지 주소에서 유도)가 allowlist 밖이면 **connect에서 바로 거부** |
| `arachne.action(op, spec, wait_s=10)` | S1 | `parse_action` → enqueue → 탭 회신 대기 | 화이트리스트 액션 1건, 결과(`done`·`result`)를 바로 반환(최대 30초). `wait_s=0` 이면 큐만 |
| `arachne.disconnect(op)` | S1 | admin_left | 세션 반납 |
| `arachne.plan(op, steps)` | S2 | 시퀀스 시험 실행 + 단계별 결과 | 저장 아님 |
| `arachne.save_recipe(op, name, steps)` | S2 | `POST /agent/recipes?op=` | **사람 승인 필요** |

- **도구 이름:** 위 표의 `arachne.` 은 MCP 서버 이름(`server.py:_NAME`)이다 — 실제 등록 이름은 접두어 없는 `list_sessions` 등.
- **에이전트 흐름:** `list_sessions` → `connect` → `action {"action":"observe"}`(반복 요소 묶음·버튼·입력칸과
  셀렉터) → `click`/`wait`/`extract` → `disconnect`. `observe` 는 페이지를 바꾸지 않는 읽기 전용 액션이다.
- **점유 중엔 빠른 폴링:** MCP 가 점유한 op 는 관리 화면이 없어도 "관리자 있음"으로 본다(`mcp_holds`).
  전에는 connect 10초 뒤 로더가 20초 간격 폴링으로 떨어져 액션이 늦게 실행됐다.
- **Host 검사는 게이트가 요청마다:** localhost·`PUBLIC_URL`·현재 터널 주소만 허용(SDK 의 정적 검사는 끔 —
  기동 후 정해지는 터널 주소를 421 로 거부했다).
- **실제 에이전트 검증:** `scripts/agent_eval.py` — 헤드리스 크롬으로 샘플 상점을 연결해 두고 `claude -p` 에
  op 없이 과제를 줘서 10개 상품을 모두 가져오는지 본다(비용이 들어 CI 밖, 손으로 실행).
- **`script`/`eval` 액션은 MCP 표면에 노출하지 않는다**(`ALLOWED_ACTIONS` ∩ MCP = 13종 전체(`observe` 포함) — MCP 전용 필터 없이 그대로 통과; `script`는 애초에 `ALLOWED_ACTIONS`에 없어 제외됨).
- MCP 서버는 별 프로세스가 아니라 **컨트롤 서버 내 어댑터**(`adapters/mcp/`)로, 동일 registry·repo를 공유한다.

### 2.1 트랜스포트 구현 (✅ v1.2.0, `adapters/mcp/server.py` + `main.py`)

- **전송:** mcp SDK `streamable-http` 트랜스포트(1.x `FastMCP` · 2.x `MCPServer` 모두 지원 — `adapters/mcp/server.py`). FastAPI 앱과 **같은 프로세스·같은
  포트**에 `/mcp`로 마운트(별도 프로세스·별도 포트 아님 — "컨트롤 서버 내 어댑터" 원칙 그대로).
- **의존성:** `mcp` SDK는 `arachne[mcp]` extra(opt-in) — `uv sync --extra mcp`. 미설치 설치본은
  `/mcp` 자체가 마운트되지 않는다(기동 크래시 없음, `is_mcp_available()`이 함수 내부에서만
  `import mcp`를 시도).
- **활성화:** `ENABLE_MCP`(기본 `False`) — 에이전트 제어 표면은 host allowlist가 기본 거부라도
  **노출 자체를 최소화**하는 게 secure-by-default라 명시 opt-in. `/mcp`는 mcp SDK가 설치돼
  있으면 라우트 자체는 항상 마운트해두고, `ENABLE_MCP=False`거나 서버 인스턴스가 없으면
  **요청마다** 404를 반환(`_MCPGateMiddleware`, `main.py`) — FastAPI 라우트 마운트가 앱 구성
  시점 1회로 고정되는 제약을, 활성화 판단만 동적으로 분리해 우회한다.
- **세션 매니저 수명:** `StreamableHTTPSessionManager.run()`은 **인스턴스당 평생 1회만** 호출
  가능한 mcp SDK 제약이 있다. `app`은 프로세스 내 모듈 싱글톤이라 lifespan이 여러 번(재시작·
  테스트) 돌 수 있으므로, `FastMCP` 서버 객체는 **lifespan 기동마다 새로 생성**하고
  `_MCP_STATE` dict로 "지금 살아있는" 인스턴스를 게이트가 매 요청 조회한다(모듈 싱글톤으로
  두면 두 번째 기동에서 `RuntimeError: can only be called once`로 죽는다 — 실측 후 수정).
- **도구 등록:** `build_mcp_app()`(→ `_register_tools`)이 `tools.py`의 7개 함수를 `@server.tool()`로 얇게 래핑
  (repo 등 내부 DI 인자만 주입, 사용자 노출 시그니처는 순수). `MCPPolicyError`는 SDK `ToolError`("정책 거부: …")로
  바꿔 raise — mcp SDK가 MCP 에러 결과(`isError=True`)로 변환해 사유째 클라이언트에 전달—
  이 계층이 `tools.py`의 가드(host allowlist·동시성·rate-limit·TTL)를 우회하거나 삼키지 않는다
  (`tests/e2e/test_e2e_mcp_server.py`에서 실 mcp 클라이언트로 이 경로를 왕복 검증).

## 3. 정책 (단일 진실원 = 코드 상수)

```python
# domain/mcp_policy.py — 게이트가 이 상수의 존재·강제를 검증한다.
MCP_HOST_ALLOWLIST: frozenset[str] = frozenset()  # 코드 고정 목록(운영 목록은 설정 MCP_HOST_ALLOWLIST)
MCP_MAX_CONCURRENT: int = 3        # 전역 동시 세션 상한(S3 팬아웃 차단)
MCP_ACTION_MIN_INTERVAL_S: float = 1.5   # op당 액션 최소 간격(+지터)
MCP_OP_TTL_S: int = 900            # op 베어러 만료(MCP 채널 필수, 백엔드 권고 #4)
MCP_ALLOW_RECIPE_SAVE: bool = False  # S2 기본 off(사람 승인 게이트)
MCP_MAX_SEQUENCE_LEN: int = 20     # plan/save 시퀀스 길이 상한
```

- **allowlist 밖은 통과 불가:** 호스트가 코드 목록과 설정 `MCP_HOST_ALLOWLIST`(기본 `localhost,127.0.0.1,::1`) 어디에도
  없으면 거부. 공개 사이트는 운영자가 적어야 열리고(opt-in), 설정을 빈 값으로 두면 전부 거부.
  (2026-12-09 실사용 QA: 기본이 빈 목록이고 바꿀 설정이 없어 튜토리얼 3부·`run_recipe` 가 항상 거부되던 것을 고침.)
- **op TTL:** MCP가 쓰는 op 베어러는 발급 후 `MCP_OP_TTL_S` 경과 시 만료(서명·만료는 §5 P2).
- 설정으로 바꿀 수 있는 것은 호스트 목록(`MCP_HOST_ALLOWLIST`, `specs/05`)뿐이다. 나머지 상수는 코드 고정(테스트는 monkeypatch).

## 4. 게이트 강제 (verify.py)

| check | 검증 내용 |
|---|---|
| `check_mcp_allowlist_enforced` | `run_recipe`가 allowlist 검사(`_host_ok`/`host_allowed`)를 경유(AST) |
| `check_mcp_concurrency_guard` | `connect`가 `MCP_MAX_CONCURRENT` 초과 시 거부(GT-mcp-conc, 강한 단언). S3 팬아웃 불가 증명 |
| `check_mcp_no_script` | `adapters/mcp`에 `eval`/`exec`/`new Function` 토큰 부재 |
| ~~`check_mcp_save_gate`~~ | *미구현* — S2(`save_recipe`) 자체가 없어 게이트도 없음 |

- 위 3개(구현분)는 `units.json` golden_tests에 `GT-mcp` 추가 + `min_assert_count` 유지. 테스트작성자≠구현자 원칙.
- bun 클라이언트 빌드/프리시니스 게이트는 변경 없음(MCP는 서버측).

## 5. 보안 (specs/08 위에 누적)

| 항목 | 1차(S0~S1) | 향후(P2) |
|---|---|---|
| op 베어러 | TTL 만료(`MCP_OP_TTL_S`) | HMAC 서명·회수 |
| 호스트 인가 | 설정 `MCP_HOST_ALLOWLIST`(기본 `localhost,127.0.0.1,::1` — 공개 사이트는 opt-in, 빈 값=전부 거부) | 도메인 정책 + 설정 |
| 동시성 | 전역 상한 registry 강제 | 작업자별 쿼터 |
| rate-limit | op당 최소 간격 + 지터 | 토큰버킷·백오프 |
| 감사 | *미구현* — MCP 도구 호출 자체 로깅 없음(큐 투입은 세션 레지스트리 경유) | MCP 호출 INFO 로깅(op·tool·host) → 감사 로그 영속 |

- ADMIN_TOKEN·op 베어러 모델 **그대로 유지**(`require_admin` opt-in). MCP 도구도 토큰 게이트 하에 —
  `/mcp` 는 `main._mcp_request_authorized` 가 `Authorization: Bearer`/`X-Admin-Token` 헤더로 강제한다
  (v1.3.0 까지는 이 게이트가 없어 `ENABLE_MCP=1` 이면 무인증이었다 — CHANGELOG Security).
- **MCP 액션 표면에 별도 필터가 없다** — `arachne.action`은 `ALLOWED_ACTIONS`를 그대로 통과시키므로,
  화이트리스트가 자라면(현재 13종) MCP로 도달 가능한 액션도 같이 자란다. `read_clipboard`(실험적)·
  `fetch_image`(실험적) 둘 다 이 경로로 MCP 에이전트가 트리거 가능 — 둘 다 브라우저가 강제하는
  조건(clipboard 권한 사전승인+탭 포커스 / 대상 페이지에 실제 `<img>` 존재)이 있어 임의 오남용
  범위는 제한적이지만, 각 액션 자체의 보안 경계는 `specs/08` §1에 이미 기술된 것과 동일하게 적용됨.

## 6. Golden Test

- **GT-mcp**: S0 라운드트립 — `list_recipes`→`run_recipe`→`get_result`, allowlist 밖 호스트 거부.
- **GT-mcp-conc**: `MCP_MAX_CONCURRENT` 초과 `connect` 거부(동시성 상한·S3 차단).
- **GT-mcp-no-script** *(미등록 — units.json·테스트 라벨 없음; `script` 부재는 게이트 `check_mcp_no_script`가 정적 검사, S2 저장 게이트는 미구현)*.
- **GT-mcp-unit**(`tests/unit/test_mcp_units.py`): `host_gate`(Host/Origin·터널 주소), `await_action_result`, `connected_sessions`, `_Holder` TTL, 설정 `MCP_HOST_ALLOWLIST` 파싱.
- **GT-mcp-server**(✅ v1.2.0, `tests/e2e/test_e2e_mcp_server.py`): 실 mcp SDK 클라이언트로
  `ENABLE_MCP=1` 실 서버(uvicorn, `/mcp`)에 접속해 (1) 도구 목록이 정확히 7종인지,
  (2) 미연결 op의 `action`이 MCP 에러 결과로 거부되는지, (3) connect→action→get_result→
  disconnect 정상 경로가 성공하는지 실 프로토콜 왕복으로 검증. (4) 실제 탭(헤드리스 크롬)에서
  list_sessions→connect→(11초 대기)→observe→click→extract 로 더보기 뒤 상품까지 10개를 받는지.
  `arachne[mcp]` 미설치 시 skip.

## 7. S0 구현 계약 (실행자용 — 게이트가 강제하는 정확한 시그니처)

```python
# src/arachne/domain/mcp_policy.py
MCP_HOST_ALLOWLIST: frozenset[str] = frozenset()  # 코드 고정 목록(비어 있음 — 테스트가 교체)
DEFAULT_HOSTS: str = "localhost,127.0.0.1,::1"      # 설정 MCP_HOST_ALLOWLIST 의 기본값(내 컴퓨터만)
MCP_MAX_CONCURRENT: int = 3
MCP_ACTION_MIN_INTERVAL_S: float = 1.5
MCP_OP_TTL_S: int = 900
MCP_ALLOW_RECIPE_SAVE: bool = False
MCP_MAX_SEQUENCE_LEN: int = 20

def parse_hosts(raw: str | None) -> frozenset[str]: ...   # "a.com, localhost" → 소문자 집합

def host_allowed(host: str | None, configured: frozenset[str] = frozenset()) -> bool:
    """코드 고정 목록(런타임 참조, monkeypatch 가능) 또는 설정 목록(configured)에 있으면 True."""
    import arachne.domain.mcp_policy as p
    if not host:
        return False
    h = host.lower()
    return h in p.MCP_HOST_ALLOWLIST or h in configured
# adapters/mcp/tools.py: _host_ok(host) = host_allowed(host, parse_hosts(settings.MCP_HOST_ALLOWLIST))
```

```python
# src/arachne/adapters/mcp/tools.py  (+ adapters/mcp/__init__.py)
class MCPPolicyError(Exception): ...  # 정책 위반 → 거부

async def list_recipes(site_id: str | None = None, *, repo) -> list[dict]:
    return await repo.list_recipes(site_id)      # None 이면 전부

async def run_recipe(op: str, recipe_id: str, *, repo) -> dict:
    recipe = await repo.get_recipe(recipe_id)
    if recipe is None:
        raise MCPPolicyError("recipe 없음")
    if not _host_ok(recipe.get("host")):         # ← allowlist 강제(게이트 검사 지점)
        raise MCPPolicyError(f"host 비허용: {recipe.get('host')}")
    steps = list(recipe.get("steps") or [])
    if recipe.get("extract"):                     # 저장된 추출 단계를 끝에 붙인다(UI 불러오기와 같은 규칙)
        steps.append(recipe["extract"])
    if len(steps) > mcp_policy.MCP_MAX_SEQUENCE_LEN:        # ← 시퀀스 길이 상한
        raise MCPPolicyError("step 상한 초과")
    try:                                          # ★ 발행 시점 화이트리스트 재검증
        validated = parse_steps(steps)            # POST /agent/replay 와 같은 함수(domain/actions.py)
    except StepsError as e:
        raise MCPPolicyError(f"비허용 step: {e}")
    ref_url = await repo.last_client_url(op)      # frame_* same-origin 방어(HTTP 경로와 같은 판정)
    for v in validated:
        if frame_origin_violation(v, ref_url):
            raise MCPPolicyError("frame cross-origin 차단: …")
    for v in validated:                           # 전 step 통과 후에만 원자 발행
        SESSIONS.enqueue(op, {"cmd": "action", "spec": v.model_dump()})
    return {"enqueued": len(validated), "op": op}

async def get_result(op: str) -> dict:
    return SESSIONS.status(op)
```

- **호출 계약 핵심**: `run_recipe`는 액션을 *생성*하지 않고 저장된 `steps`(+`extract`)만 발행. 발행 전 `host_allowed` 통과 필수(거부 시 큐 무발행). `script` eval 경로 없음.
- **★ 발행 시점 재검증(D-mcp-revalidate, 전수 리뷰 반영)**: 저장 검증 단일 방어선에 의존하지 않는다. 각 step을 `parse_steps`(→ `parse_action`)로 **다시** 화이트리스트 검증하고(다른 경로로 DB에 들어온 `script` step도 차단), `MCP_MAX_SEQUENCE_LEN` 상한을 확인하며, **전 step 통과 후에만 원자 발행**(중간 실패 시 부분 발행 금지). 발행 페이로드는 정규화 모델(`v.model_dump()`)이라 extra 필드 밀반입 불가.
- 검증: `uv run python scripts/verify.py` → unit 1.18/1.19 실재 + GT-mcp green + `check_mcp_allowlist_enforced`·`check_mcp_no_script` PASS.

### 7.1 S1 구현 계약 (단발 액션 + 동시성·rate-limit·TTL)
> 아래는 골격이다. 정본은 `adapters/mcp/tools.py` — 현재 코드는 여기에 §7.2 하드닝(좀비 sweep·host 바인딩·connect 시 host 거부)과
> `action`의 결과 대기(`wait_s`, 기본 10초·최대 30초 — `{done, result}` 반환, `wait_s<=0`이면 `{enqueued:1}`)가 더해져 있다.
```python
# adapters/mcp/tools.py 에 추가
import threading
import time

from arachne.domain.actions import parse_action  # 화이트리스트 검증(script 거부)


class _Holder:
    """MCP가 점유한 활성 세션(동시성·rate·TTL 강제). 인메모리·프로세스 단일."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: dict[str, dict] = {}  # op -> {connected_at, last_action_at}

    def connect(self, op: str, host: str | None = None) -> None:
        with self._lock:
            self._sweep_expired()                       # TTL 지난 좀비 슬롯 청소(§7.2)
            if op in self._active:                      # 재연결은 갱신(상한 미증가)
                self._active[op]["connected_at"] = time.monotonic()
                return
            if len(self._active) >= mcp_policy.MCP_MAX_CONCURRENT:   # ← S3 팬아웃 차단
                raise MCPPolicyError(f"동시 세션 상한 초과({mcp_policy.MCP_MAX_CONCURRENT})")
            self._active[op] = {"connected_at": time.monotonic(), "last_action_at": None}  # 0.0이면 갓 부팅한 호스트에서 첫 액션 거부

    def gate_action(self, op: str) -> None:
        with self._lock:
            s = self._active.get(op)
            if s is None:
                raise MCPPolicyError("미연결 op(connect 먼저)")
            now = time.monotonic()
            if now - s["connected_at"] > mcp_policy.MCP_OP_TTL_S:    # ← TTL 만료
                del self._active[op]
                raise MCPPolicyError("세션 만료(TTL)")
            last = s["last_action_at"]
            if last is not None and now - last < mcp_policy.MCP_ACTION_MIN_INTERVAL_S:  # ← rate
                raise MCPPolicyError("rate-limit: 액션 간격 미달")
            s["last_action_at"] = now

    def disconnect(self, op: str) -> None:
        with self._lock:
            self._active.pop(op, None)


_HOLDER = _Holder()


async def connect(op: str, host: str | None = None, *, repo: Any = None) -> dict:
    resolved_host = host
    if resolved_host is None and repo is not None:
        last_url = await repo.last_client_url(op)   # op→host 자동 유도(D-mcp-auto-host)
        if last_url:
            resolved_host = urlparse(last_url).hostname
    if resolved_host is not None and not _host_ok(resolved_host):
        raise MCPPolicyError(f"host 비허용: {resolved_host} — 서버 설정 MCP_HOST_ALLOWLIST 에 …")
    _HOLDER.connect(op, resolved_host)  # 동시성 상한 강제 + host 바인딩
    SESSIONS.mark_admin(op)
    return SESSIONS.status(op)


async def action(op: str, spec: dict, wait_s: float = 10.0, *, repo=None) -> dict:
    try:
        validated = parse_action(spec)  # 화이트리스트(script/eval 거부)
    except Exception as e:
        raise MCPPolicyError(f"비허용 액션: {e}")
    if repo is not None and frame_origin_violation(validated, await repo.last_client_url(op)):
        raise MCPPolicyError("frame cross-origin 차단: …")   # HTTP /agent/action 과 같은 방어
    _HOLDER.gate_action(op)         # TTL + host + rate-limit
    seq, _ = SESSIONS.result_since(op, 0)
    SESSIONS.enqueue(op, {"cmd": "action", "spec": validated.model_dump()})
    if wait_s <= 0:
        return {"op": op, "action": validated.action, "enqueued": 1}
    res = await await_action_result(SESSIONS, op, seq, validated.action, min(wait_s, 30.0))
    ...  # 회신 오면 {"done": True, "result": verify}, 아니면 {"done": False, "connected", "hint"}


async def disconnect(op: str) -> dict:
    _HOLDER.disconnect(op)
    return {"op": op, "disconnected": True}
```
- **계약 핵심**: 라이프사이클 `connect → action* → disconnect`. `connect`가 `MCP_MAX_CONCURRENT` 초과 시 거부(S3 차단). `action`은 화이트리스트 검증(script 거부) + TTL + rate-limit. 미연결 op의 `action`은 거부.
- 검증: GT-mcp-conc green + `check_mcp_concurrency_guard`(S1 가드 상수 3종 참조) PASS.

### 7.2 S1 하드닝 (★ 전수 리뷰 반영 — D-mcp-revalidate)
- **좀비 슬롯 sweep:** `connect`는 상한 검사 **전에** `_active`의 TTL 만료 슬롯을 청소한다. `connect`만 하고 `action`을 안 부른 채 방치된 op가 동시성 상한(`MCP_MAX_CONCURRENT`)을 영구 점유해 정당한 새 연결을 거부(DoS)하는 것을 막는다.
- **host 바인딩(명시 + 자동 유도, D-mcp-auto-host):** `connect(op, host=None, *, repo=None)`. host를 넘기면 `connect`가 **그 자리에서** allowlist를 검사해 밖이면 거부하고(설정 이름을 담은 사유), 통과한 값은 `_active[op]["host"]`에 보관해 `gate_action`이 매 액션 다시 검증한다(가드 누적, §1). host를 생략하고 `repo`를 넘기면 `repo.last_client_url(op)`(op의 최근 수집 봉투 `client_meta.url`)에서 hostname을 자동 유도해 바인딩 — 호출자가 host 인자를 깜빡해도 allowlist가 무방비로 뚫리지 않는다. repo도 host도 없으면 미바인딩(하위호환, S1 기본 계약만 적용 — op→host 매핑이 없는 호출(테스트·MCP 서버 미연동)과의 호환).
- **frame same-origin(서버측):** `run_recipe`·`action`(repo 주입 시)도 `domain/actions.frame_origin_violation`으로 `frame_extract`/`frame_tour` 대상이 op의 최근 페이지와 다른 출처면 거부 — HTTP `/agent/action`·`/agent/replay`와 같은 판정(`specs/22 §6`).
- **정규화 발행:** `action`도 `parse_action(spec).model_dump()`를 발행 — 원본 `spec`의 extra 필드 밀반입 차단(HTTP 경로와 일관).

## 8. E2E 검증 범위 + 향후 계획 (다계정 개인화 비교)

### 8.1 자동 E2E가 덮는 것 / 못 덮는 것
| 영역 | 자동(Playwright+터널) | 수동(사람 북마크릿) |
|---|---|---|
| 라이브 파이프(주입→폴링→액션→extract→verify) | ✅ 실 네이트로 실측(`test_live_tunnel_nate`, `count>0`) | — |
| PNA 우회(공개 URL) | ✅ `window._aaq=="object"` 확인 | — |
| 북마크릿 `javascript:` 래퍼 | ⚠️ 우회(로더 직접 주입) — `_build_bookmarklet` 단위로 별도 | ✅ 실제 클릭 |
| **실 로그인 세션 기반 우회**(Zero-Footprint 핵심) | ❌ 새 익명 컨텍스트라 불가 | ✅ **사람 실세션 필수** |
| 봇 감지 현실성 | ⚠️ 헤드리스 핑거프린트 ≠ 사람 브라우저 | ✅ 실제 환경 |

- **Playwright = 실 Chromium 엔진**이라 공개 페이지 라이브 파이프는 *진짜* E2E다. 단 **로그인 벽 우회·실세션**은 익명 컨텍스트로 재현 불가 → **수동 영역**(§8.2).

### 8.2 수동 실세션 E2E 절차 (로그인 사이트 — 사람 브라우저)
1. 서버 + cloudflared 공개 URL 기동(공개 URL 필수, `D-pna`).
2. `POST /agent/operators` 로 op 발급 → 북마크릿 코드 획득(`/ui` 북마크릿 탭).
3. **사람이** 자기 브라우저에서 **로그인된** 타겟에 접속 → 북마크릿 클릭(실세션 주입).
4. `/ui` 교정 콘솔에서 op 선택 → 연결(🟢) 확인 → 액션 타임라인으로 추출 교정 → 레시피 저장.
5. 실수집: `run_recipe(op, recipe_id)` → 그 사람 세션에서 추출 → collect.

### 8.3 향후 E2E: 다계정 개인화 비교 (YouTube) `[Phase 6 후보]`
**목적:** *동일 입력에 대해 계정마다 결과(추천·검색·홈피드)가 어떻게 달라지는지* 비교하는
**개인화 연구.** 대량 수집·회피가 아니라 **소수 계정 간 차이 관측**이 목적.

```
계정 A(실세션) ──북마크릿──┐
계정 B(실세션) ──북마크릿──┤→ 같은 recipe(검색어/홈피드 extract) run_recipe → 계정별 결과 비교
계정 C(실세션) ──북마크릿──┘
```

- **세션 모델:** 계정 = op 1:1(교정 세션이 곧 계정 채널). 계정별 별도 op·별도 사람 로그인.
- **동시성:** **순차 또는 `MCP_MAX_CONCURRENT` 이내 저동시성.** 이는 **S3(고동시 팬아웃) 아님** —
  목적이 *처리량/회피*가 아니라 *비교*이고 소수 계정(예: 2~5)이라 볼륨 신호가 낮다.
- **가드레일(필수):**
  - **본인/권한 있는 계정만.** 타인 계정·크리덴셜 자동입력 금지(시스템 가드: 로그인은 사람이 직접).
  - YouTube **ToS·robots 준수**, 계정당 rate-limit(`MCP_ACTION_MIN_INTERVAL_S`)·요청 간 지연.
  - **수집 최소화:** 추천/검색 결과의 *제목·순위·videoId* 위주. 개인정보·시청기록 원본 미저장.
  - 계정 식별자(쿠키/세션)는 **로컬에만**, 결과 비교 후 폐기(보존정책 P2).
- **경계 재확인:** 이 비교 연구도 §0 비목표(봇 회피·대량 스크래핑)로 미끄러지지 않게,
  **계정 수·요청량 상한**을 코드 상수로 고정하고 게이트로 강제(향후 `MCP_MAX_ACCOUNTS` 등 추가 검토).
- **E2E 산출물(예정):** `@pytest.mark.live` — 사람이 계정 A/B 로그인+북마크릿 → 같은 recipe
  `run_recipe` → 계정별 `extract` 결과 diff 리포트. (로그인은 수동, 비교·수집은 자동.)

## Negative (하지 말 것)
- ❌ 봇 감지 회피·핑거프린트 위조·세션 풀 로테이션·우회 프록시 (탐지 회피용 기능 일체)
- ❌ S3 다중 op 팬아웃 구현 ❌ allowlist 빈 채 임의 호스트 제어 ❌ 동시성 상한 우회
- ❌ MCP 표면에 `script`/`eval` 노출 ❌ 사람 승인 없는 레시피 자동 영속화
- ❌ 새 제어 어휘 신설(타입 액션 `ALLOWED_ACTIONS` 재사용) ❌ registry/repo 우회한 별도 상태
- ❌ (다계정 E2E) 타인 계정·무권한 계정 제어 ❌ 크리덴셜 자동입력(로그인은 사람) ❌ 비교 목적 벗어난 대량 계정·고동시 수집(S3화)
