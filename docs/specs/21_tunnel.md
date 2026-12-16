# 21. 공개 URL 터널 — Cloudflare Try-Tunnel · 사용자 지정 도메인

**책임:** 서버 기동 시 외부 접속 가능한 공개 URL을 확보하여 기동 로그·`/status`·WebUI에 노출한다.
브라우저 PNA(Private Network Access) 제약으로 공개 사이트 수집 시 공개 URL이 필수이므로,
**`ENABLE_TUNNEL=1` 명시 opt-in 시 cloudflared quick tunnel을 시작**한다(기본 OFF=로컬 전용).
사용자 지정 도메인(`PUBLIC_URL`)을 제공하면 터널 없이 해당 도메인을 사용한다.

> ⚠️ **quick tunnel은 임시(테스트·HTTPS 구성)용** — 재시작마다 URL이 바뀐다. **정상 서비스**는
> 고정 HTTPS 인증서 + 인바운드(고정 `PUBLIC_URL` 또는 리버스 프록시/로드밸런서)를 갖춰야 한다.

> **설계 원칙:** 터널 연결은 서버 가용성에 영향을 주지 않는다.
> 터널 성공/실패와 무관하게 서버는 즉시 요청을 받을 수 있어야 한다(블로킹 금지).

---

## 1. 동작 모드 (우선순위 순)

```
[1] PUBLIC_URL 설정됨            →  해당 URL을 BASE_URL로 확정(static). 터널 미시작. ENABLE/DISABLE 무시.
[2] ENABLE_TUNNEL=1 (DISABLE 아님) →  백그라운드 try-tunnel 시작(pending→connected). URL 확보 시 BASE_URL 업데이트.
[3] (기본) 또는 DISABLE_TUNNEL=1  →  터널 미시작(disabled). localhost 전용.
[4] cloudflared 미설치(모드 2 중)  →  WARN 후 계속. BASE_URL = null(missing).
```

- **기본 OFF(★ 변경):** 아무 플래그 없으면 터널을 시작하지 않는다(로컬 전용). 임시 공개 HTTPS는 `ENABLE_TUNNEL=1`로 **명시 opt-in**.
- **`DISABLE_TUNNEL`은 kill-switch:** `ENABLE_TUNNEL=1`과 동시 설정 시 **DISABLE이 우선**(off).
- **중요(비블로킹):** 모드 [2]는 **비동기 백그라운드**다. 서버는 URL 확보를 기다리지 않고 즉시 ready. `/status.base_url`은 처음엔 `null`, URL 확보 후 채워진다.

## 2. Config 항목

| 키 | 환경변수(alias 포함) | 타입 | 기본값 | 설명 |
|---|---|---|---|---|
| `PUBLIC_URL` | `ARACHNE_PUBLIC_URL` | str | `""` | 사용자 지정 공개 도메인. `https://` 포함 필수. 설정 시 터널 미시작(최우선). **정상 서비스 권장(고정 인증서·인바운드).** |
| `ENABLE_TUNNEL` | `ARACHNE_ENABLE_TUNNEL` | bool | `False` | `True`면 cloudflared **임시** quick tunnel 시작(테스트·HTTPS 구성용). 빈값/None→False 정규화. |
| `DISABLE_TUNNEL` | `ARACHNE_DISABLE_TUNNEL` | bool | `False` | kill-switch. `True`면 `ENABLE_TUNNEL`보다 우선해 터널 완전 억제. `PUBLIC_URL` 설정 시 무관. |
| `ARACHNE_PORT` | `ARACHNE_PORT` | int | `8000` | cloudflared가 가리킬 로컬 포트. **환경변수는 반드시 `ARACHNE_PORT`** — 표준 `PORT`와 충돌 방지. |
| `TUNNEL_WAIT_SECS` | `ARACHNE_TUNNEL_WAIT_SECS` | int | `15` | URL 탐지 백그라운드 타임아웃(초). 범위: 5~60. |

> ⚠️ **`PORT` 환경변수 사용 금지.** `PORT`는 Heroku·Railway·Docker 등 플랫폼이 uvicorn
> 바인딩 포트로 예약한 표준 변수다. `Settings.ARACHNE_PORT`는 반드시 `ARACHNE_PORT`
> 환경변수만 읽어야 한다(pydantic AliasChoices에 `PORT` 포함 금지).

## 3. Cloudflare Try-Tunnel (§1 모드 [2]) — 백그라운드 실행

### 3-1. 시작 조건
- `PUBLIC_URL == ""` AND `ENABLE_TUNNEL == True` AND `DISABLE_TUNNEL == False`
- `shutil.which("cloudflared") is not None`

조건 미충족 시 → 스킵(disabled/로컬 전용). `_proc = None` 유지. cloudflared 미설치 시 WARN.
시작 시 **임시 터널 경고 로깅**(재시작마다 URL 변경 · 정상 서비스는 고정 인증서·인바운드).

### 3-2. lifespan 연동

```python
# lifespan yield 전:
_tunnel = TunnelManager()
app.state.base_url = None          # 즉시 null로 초기화
app.state.tunnel_mode = "pending"  # 아직 결정되지 않음

if settings.PUBLIC_URL:                                   # [1] 정적 지정(최우선)
    app.state.base_url = settings.PUBLIC_URL
    app.state.tunnel_mode = "static"
elif settings.ENABLE_TUNNEL and not settings.DISABLE_TUNNEL:  # [2] 임시 터널 opt-in
    app.state.tunnel_mode = "pending"
    logger.warning("⚠ quick tunnel은 임시용 — 정상 서비스는 고정 HTTPS·인바운드 필요")
    # 백그라운드 태스크 — lifespan을 블로킹하지 않음
    tunnel_task = asyncio.create_task(
        _tunnel.start_background(app.state, settings.ARACHNE_PORT, settings.TUNNEL_WAIT_SECS)
    )
else:                                                     # [3] 기본/kill-switch → 로컬 전용
    app.state.tunnel_mode = "disabled"

yield  # 서버 즉시 ready

# lifespan 종료(워커 정리 뒤):
if tunnel_task: tunnel_task.cancel()
await _tunnel.stop()
```

### 3-3. `TunnelManager` 공개 인터페이스

`TunnelManager`에는 **`start_background`와 `stop` 두 메서드만 존재**한다.
`start()` 같은 동기 대기 메서드는 추가·유지 금지(lifespan 블로킹 오용 방지).

```python
class TunnelManager:
    async def start_background(self, state: Any, port: int, wait_secs: int) -> None: ...
    async def stop(self) -> None: ...
```

### 3-4. `TunnelManager.start_background(state, port, wait_secs)` 동작

```
1. asyncio.create_subprocess_exec("cloudflared", "tunnel", "--url",
       f"http://localhost:{port}", "--no-autoupdate", shell=False)
2. asyncio.wait_for(URL 탐지 루프, timeout=wait_secs)
   - 성공: state.base_url = url; state.tunnel_mode = "connected"; INFO 로그
   - 타임아웃: state.tunnel_mode = "timeout"; WARN 로그
   - cloudflared 미설치: state.tunnel_mode = "missing"; WARN 로그
3. URL 탐지 후에도 _proc은 lifespan 종료까지 유지(터널 연결 유지).
   타임아웃 후에도 _proc 유지 — 늦게 URL이 나타나도 재감지하지 않음(의도된 한계).
```

### 3-4. URL 추출 패턴
```
정규식: https://[a-z0-9-]+\.trycloudflare\.com
소스: cloudflared stdout+stderr 통합 스트림 (stderr=STDOUT)
```

### 3-5. `_proc` 수명 (구 3-4)
- **정상:** lifespan 종료 → SIGTERM → 3s 대기 → SIGKILL.
- **타임아웃:** `_proc` 계속 유지(터널 연결 지속 시도 가능). lifespan 종료 시 위와 동일 정리.
- **`_proc` 예외 종료(returncode ≠ 0, ≠ -15):** WARN 로그. 서버 중단 없음.

## 4. `tunnel_mode` 상태값

`/status` 및 WebUI에 `tunnel_mode` 필드로 노출한다. 가능한 값:

| 값 | 설명 | WebUI 표시 |
|---|---|---|
| `"pending"` | 백그라운드 탐지 진행 중 | 연결 중… 스피너 |
| `"connected"` | trycloudflare URL 확보됨 | 🟢 공개 URL 링크+복사 버튼 |
| `"static"` | `PUBLIC_URL`로 설정됨 | 🟢 사용자 지정 URL 링크+복사 버튼 |
| `"disabled"` | 기본(터널 미사용) 또는 `DISABLE_TUNNEL=true` (의도적) | ⚪ 로컬 전용 배지 (오류 아님) |
| `"missing"` | cloudflared 미설치 또는 실행 실패 | 🟡 cloudflared 없음 안내 |
| `"timeout"` | URL 탐지 타임아웃 | 🟡 터널 연결 실패 안내 |

`"pending"` → 일정 시간 후 `"connected"` 또는 `"timeout"/"missing"`으로 전이.

## 5. BASE_URL 전파

| 소비처 | 설명 |
|---|---|
| **기동 로그** | `PUBLIC_URL`·로컬 전용 결정 즉시 출력. 임시 터널은 백그라운드 완료 시 출력. |
| **`/status`** | `base_url: str \| null`, `tunnel_mode: str` 두 필드 추가. |
| **MCP Host 검사** | `/mcp`의 Host/Origin 허용 목록에 `PUBLIC_URL`·현재 `base_url` 호스트를 요청마다 포함(`adapters/mcp/host_gate.py`, `specs/18`). |
| **`GET /agent/loader.js`** | `SERVER_URL` 치환: `app.state.base_url` 우선, 없으면 요청 origin 폴백(현 동작 유지). 구체 구현은 §5-A 참조. |
| **WebUI 현황 탭** | `tunnel_mode`로 상태 배지 구분(§4 표). `pending`이면 폴링 갱신. 구체 구현은 §5-B 참조. |
| **북마크릿 생성** | `POST`/`GET /agent/operators`가 `_server_origin()`(아래 §5-A)으로 북마크릿 서버 주소를 채움. `install.html`은 정적 안내문뿐. |

### §5-A. `GET /agent/loader.js` SERVER_URL 치환 — `api/v1/identity.py`

`_server_origin(request)` 함수를 다음과 같이 수정:

```python
def _server_origin(request: Request) -> str:
    public = getattr(request.app.state, "base_url", None)
    if public:
        return public.rstrip("/")
    return str(request.base_url).rstrip("/")
```

- `app.state.base_url`이 설정된 경우(모드 1·3 연결 완료) 해당 값을 SERVER_URL로 사용.
- `null`(모드 2·3 pending/timeout)이면 기존 동작(request.base_url) 유지.
- **테스트:** GT-loader-baseurl — `app.state.base_url` 설정 시 `/agent/loader.js` 응답 body에 해당 origin 포함 단언.

### §5-B. WebUI 현황 탭 tunnel_mode 배지 — `src/arachne/ui/ts/app.ts`(→ `ui/app.js`)

`loadOverview()` 함수 내에서 `/status` 응답의 `tunnel_mode`와 `base_url`을 읽어 배지 표시:

```javascript
// loadOverview() 내, s = /status 응답
const tunnelBadge = {
  pending:   '<span class="badge warn">연결 중… ⏳</span>',
  connected: `<span class="badge ok">🟢 ${esc(s.base_url || '')}</span>`,
  static:    `<span class="badge ok">🟢 ${esc(s.base_url || '')} (지정)</span>`,
  disabled:  '<span class="badge muted">⚪ 로컬 전용</span>',
  missing:   '<span class="badge warn">🟡 cloudflared 없음</span>',
  timeout:   '<span class="badge warn">🟡 터널 연결 실패</span>',
}[s.tunnel_mode] || '<span class="badge muted">알 수 없음</span>';
$('tunnelStatus').innerHTML = tunnelBadge;

// pending 상태면 5s마다 재폴링
if (s.tunnel_mode === 'pending') {
  setTimeout(loadOverview, 5000);
}
```

HTML에 `id="tunnelStatus"` 요소 추가 (현황 탭 내 적절한 위치).
CSS 클래스 `.badge`, `.badge.ok`, `.badge.warn`, `.badge.muted`는 기존 스타일에서 `.ok`·`.warn` 계열 재사용 또는 신규 추가.

- **테스트:** GT-tunnel-webui — `/status` mock으로 각 tunnel_mode 값이 올바른 배지 HTML을 생성하는지 단언 (JS 단위 테스트 또는 Python TestClient + HTML parse).

## 6. 기동 로그 예시

```
# [1] PUBLIC_URL 설정
INFO  🌐 공개 URL(사용자 지정): https://arachne.example.com
🔑 Arachne WebUI:  https://arachne.example.com/ui?token=<TOKEN>   ← print(콘솔 전용, specs/08 §5)

# [3] 기본(로컬 전용) / DISABLE_TUNNEL kill-switch
INFO  터널 미사용(기본) — 로컬 전용. 임시 공개 HTTPS는 ENABLE_TUNNEL=1.
INFO  터널 비활성(DISABLE_TUNNEL kill-switch가 ENABLE_TUNNEL보다 우선) — 로컬 전용.

# [2] ENABLE_TUNNEL — 백그라운드 터널 (서버 기동 즉시 ready)
INFO  서버 ready. cloudflared 임시 터널 연결 백그라운드 진행 중…
WARN  ⚠ cloudflared quick tunnel은 임시(테스트·HTTPS 구성)용 — 재시작마다 URL 변경. …
# (수 초 후, 백그라운드에서)
INFO  🌐 공개 URL: https://loud-frog-99.trycloudflare.com
INFO  WebUI: https://loud-frog-99.trycloudflare.com/ui

# [4] cloudflared 미설치
WARN  cloudflared 미발견 — 로컬 전용(tunnel_mode=missing). PUBLIC_URL 또는 cloudflared 필요.
```

## 7. 설정 검증 규칙

- `PUBLIC_URL` 비어있지 않으면서 `http://` 또는 `https://`로 시작하지 않으면 → **기동 시 ValueError** (조용한 오용 차단).
- `PUBLIC_URL` + `DISABLE_TUNNEL=true` 동시 설정: `PUBLIC_URL` 우선(`tunnel_mode="static"`), WARN.
- `TUNNEL_WAIT_SECS` 범위 5~60 위반 → 15로 폴백 + WARN.
- `ARACHNE_PORT` 환경변수만 읽음(pydantic `AliasChoices("ARACHNE_PORT")` 단독). `PORT`는 alias 목록 금지.

## 8. 보안 제약

- cloudflared 경로는 `shutil.which("cloudflared")`로만 결정. `shell=False` 강제.
- try-tunnel URL은 임시·재시작마다 변경 → 북마크릿은 `base_url` 기반 동적 발급.
- 터널 연결 시 `ADMIN_TOKEN` 미설정이면 WARN (`specs/08`). *미구현* — 관리 인증이 기본 ON(자동 생성 토큰)이라 별도 경고는 없다. 인증을 끈 경우(`ARACHNE_DISABLE_AUTH`)만 기동 경고.

## 9. Negative (하지 말 것)

- ❌ **터널 연결 동안 lifespan 블로킹** — `yield` 전에 `await _tunnel.start()`를 동기 호출 금지. 반드시 `asyncio.create_task`.
- ❌ **`TunnelManager.start()` 메서드 추가·유지** — `start_background`와 `stop` 외 공개 메서드 금지. `start()`는 lifespan 블로킹 오용을 유발하는 데드코드.
- ❌ `PORT` 환경변수를 `ARACHNE_PORT` alias에 포함(pydantic AliasChoices에 `"PORT"` 추가 금지).
- ❌ 터널 실패 시 서버 기동 중단.
- ❌ `shell=True`로 cloudflared 실행.
- ❌ 터널 서브프로세스를 lifespan 밖에서 생성.
- ❌ `"disabled"` 상태를 WebUI에서 오류 배지로 표시(`DISABLE_TUNNEL=true`는 정상 상태).
- ❌ try-tunnel을 CloudFlare 유료 Named Tunnel과 혼용.

## 10. Golden Test 매핑

| 레이블 | 검증 내용 |
|---|---|
| **GT-tunnel-extract** | cloudflared stdout mock → BASE_URL 정상 파싱 (parse_tunnel_url 단위) |
| **GT-tunnel-timeout** | `TUNNEL_WAIT_SECS` 초과 → `tunnel_mode="timeout"`, `base_url=null` |
| **GT-public-url-config** | `PUBLIC_URL=https://example.com` → 터널 미시작, `/status.base_url == "https://example.com"`, `tunnel_mode="static"` |
| **GT-disable-tunnel** | `DISABLE_TUNNEL=true` → 터널 미시작, `tunnel_mode="disabled"` (WebUI 오류 배지 아님 단언) |
| **GT-url-validation** | 스킴 없는 `PUBLIC_URL` → `ValidationError` (기동 실패 단언) |
| **GT-tunnel-cleanup** | lifespan 종료 → cloudflared 서브프로세스 SIGTERM 수신 단언 |
| **GT-tunnel-nonblocking** | **임시 터널(§1 [2])** 기동 시 서버가 터널 URL 확보 **전에** `/health` 응답 200 반환 단언. 구현 조건: `patch("asyncio.create_subprocess_exec")` + 무한 대기 mock stdout으로 터널을 영구 pending 상태로 고정. `asyncio.sleep(0)` 한 번 양보 후 `/health` 200 확인. `DISABLE_TUNNEL=True`로 터널을 끄는 방식 금지 — 비블로킹을 실제로 검증해야 함. |
| **GT-tunnel-webui** | 관리 WebUI HTML에 `#tunnelStatus` 요소 + 배지 매핑 존재 단언(`tests/integration/test_tunnel_app.py`, `tests/unit/test_tunnel_manager.py`). 실제 렌더링(`loadOverview()` 실행) 단언은 아님. |
| **GT-loader-baseurl** | `app.state.base_url = "https://t.example.com"` 설정 시 `GET /agent/loader.js?op=test` 응답 body에 `https://t.example.com` origin 포함 단언. `app.state.base_url = None`이면 request origin 폴백 단언. |

## 11. 의존 스펙

- `specs/05_config.md` — Settings 추가 (`PUBLIC_URL`, `ENABLE_TUNNEL`, `DISABLE_TUNNEL`, `ARACHNE_PORT`, `TUNNEL_WAIT_SECS`)
- `specs/06_observability.md` — `/status.base_url`, `/status.tunnel_mode` 필드 추가
- `specs/08_security_legal.md` — 터널 연결 시 `ADMIN_TOKEN` 미설정 경고
- `specs/19_deployment_scaling.md` — 공개 URL 없이 외부 수집 불가 한계 명시

## 12. 의도된 한계 (Limitations)

- 타임아웃 후 cloudflared 프로세스는 살아있으나 URL 재감지 없음 — 재시작 필요.
- try-tunnel URL은 재시작마다 변경 — 고정 URL이 필요하면 `PUBLIC_URL` 사용.
- `/status.base_url`은 `pending` 상태에서 `null`이므로 즉시 URL이 필요한 클라이언트는 폴링 필요.
