# 05. Config / Settings — 설정 계약

**책임:** 환경변수/`.env`에서 설정을 로딩하고 검증한다. 단일 진실원 = `src/arachne/config.py:Settings`.
**해소:** 리뷰 A3·A7·D3.

---

## 설정 항목 Contract
| 키 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `DB_URL` | str | `sqlite:///arachne.db` | SQLite 경로(WAL, 기본). `postgresql://...`/`postgres://...`면 PostgreSQL(옵션, `arachne[postgres]` extra 필요) — `get_repo()`가 스킴으로 자동 분기(D-pg-optional, `specs/30`) |
| `TARGETS` | str(JSON) → dict | `{}` | 타겟 등록(`specs/50`). `{host: {version, script, actions, entry?}}` |
| `ALLOW_ORIGINS` | str/list → list | `["*"]` | CORS 허용 출처. CSV/JSON 문자열 파싱 |
| `ADMIN_TOKEN` | str | `""` | 관리 인증 토큰(`specs/08 §5`). 빈 값이면 기동 시 자동 생성(secure-by-default). **DISABLE_AUTH보다 우선** |
| `DISABLE_AUTH` | bool | `False` | 무인증 명시 opt-out(`ARACHNE_DISABLE_AUTH`). 빈 문자열/None은 `False`로 정규화(D-flag-normalize) |
| ~~`HMAC_SECRET`~~ | — | — | **제거됨**(D-hmac-drop, `specs/08 §6`). 死코드라 삭제 — 무결성 필요 시 실구현으로 재도입 |
| `LOG_LEVEL` | str | `INFO` | 로깅 레벨(`specs/06`) — *미구현, 로드맵*. 현재는 `main.py`가 INFO 고정 |
| `RATE_LIMIT_RPS` | float | `1.0` | *미구현, 로드맵.* 실타겟(외부 사이트) 수집 시 예의 있는 크롤 속도 상한 — 아래 `RATE_LIMIT_ENABLED`/`RATE_LIMIT_PER_MINUTE`(이미 구현된, 우리 API 자체의 분당 요청 상한)와는 **다른 개념**(`specs/08 §7`) |
| `PUBLIC_URL` | str | `""` | 사용자 지정 공개 도메인(`https://` 포함). 설정 시 터널 무시(최우선). **정상 서비스 권장.** (`specs/21`) |
| `ENABLE_TUNNEL` | bool | `False` | `True`면 cloudflared **임시** quick tunnel opt-in(테스트·HTTPS 구성용, 기본 OFF). 빈값→False. (`specs/21`) |
| `DISABLE_TUNNEL` | bool | `False` | kill-switch — `True`면 `ENABLE_TUNNEL`보다 우선해 터널 완전 억제. (`specs/21`) |
| `ARACHNE_PORT` | int | `8000` | cloudflared가 가리킬 로컬 포트. 환경변수는 **반드시 `ARACHNE_PORT`** — 표준 `PORT`와 충돌 방지. (`specs/21`) |
| `TUNNEL_WAIT_SECS` | int | `15` | cloudflared URL 백그라운드 탐지 타임아웃(초). 범위: 5~60. (`specs/21`) |
| `RATE_LIMIT_ENABLED` | bool | `True` | `RateLimitMiddleware` on/off(`False`면 전체 비활성). 빈값→False(D-flag-normalize와 동일 패턴). (`specs/08 §7`) |
| `RATE_LIMIT_PER_MINUTE` | int | `600` | 분당 요청 상한(고정 윈도). `?op=` 없으면 IP 버킷, 있으면 op 버킷 + 그 IP의 op 트래픽 버킷(상한 ×5) — 하나라도 넘으면 429. `<=0`이면 실질 비활성. (`specs/08 §7`) |
| `RETENTION_DAYS` | int | `0` | `0`=무제한 보존(기본, 안전). `N>0`이면 `received_at` 기준 N일 경과 수집 데이터를 기동+매일 자동 정리. 음수/파싱불가는 검증기가 `0`으로 폴백. (`specs/08 §3`) |
| `ENABLE_MCP` | bool | `False` | `True`면 `/mcp`(MCP 도구 서버) 활성화(`ARACHNE_ENABLE_MCP`). `arachne[mcp]` extra(mcp SDK) 필요 — 미설치면 마운트 자체가 생략. 요청 시점 동적 게이트(D-mcp-fresh-lifespan). (`specs/18`) |
| `MCP_HOST_ALLOWLIST` | str(CSV) | `localhost,127.0.0.1,::1` | MCP로 제어할 수 있는 사이트 호스트(`ARACHNE_MCP_HOST_ALLOWLIST`). 기본값은 `domain/mcp_policy.DEFAULT_HOSTS`. 빈 값이면 전부 거부 — 공개 사이트는 여기에 적어야 열린다. (`specs/18`) |
| `ENABLE_UI` | bool | `True` | 관리 WebUI(`/ui`) on/off(`ARACHNE_ENABLE_UI`). 끄면 API·MCP만(헤드리스), 기동 배너는 URL 대신 토큰만 출력. (`specs/17`) |

## 로딩 규칙
- `pydantic_settings.BaseSettings`, `model_config = SettingsConfigDict(env_file=".env", extra="ignore")`.
- `TARGETS`·`ALLOW_ORIGINS`는 `field_validator(mode="before")`로 JSON/CSV 문자열 → 구조 파싱.
- **bool 플래그 정규화(★ D-flag-normalize):** `DISABLE_AUTH`·`DISABLE_TUNNEL`·`ENABLE_TUNNEL`·`RATE_LIMIT_ENABLED`·`ENABLE_MCP`·`ENABLE_UI`는 `field_validator(mode="before")`로 빈 문자열/None을 `False`로 정규화. `.env`의 `ARACHNE_DISABLE_AUTH=`(값 없이)가 pydantic bool 파싱 실패 → **기동 크래시**로 번지지 않도록(빈 값 = 비활성 안 함 = 안전 기본).
- **검증:** TARGETS 각 항목은 dict이어야 함. 해석할 수 없으면(깨진 JSON·객체 아님) `{}`(대상 없음)로 두되 **경고 로깅**(`arachne.config`, 조용한 무력화 금지 — `config.parse_targets`). `TUNNEL_WAIT_SECS` 범위 초과도 경고 후 15로 폴백.

## 함수/객체 시그니처 (고정)
```python
class Settings(BaseSettings): ...
settings = Settings()                 # 모듈 전역 싱글톤
def get_settings() -> Settings: ...   # api/deps.py (DI)
```
- DB 스키마 초기화 소유권: `adapters/store/db.py:init_db(db_url)` — 앱 startup(lifespan)에서 1회 호출(`specs/40`).

## Negative (하지 말 것)
- ❌ 손상 설정을 조용히 기본값으로 흡수(경고 없이) — 무력화 금지.
- ❌ `HMAC_SECRET` 등 검증 없는 死코드 설정 부활(D-hmac-drop — 실구현 없이 선점 금지).
- ❌ 외부 노출 시 `ARACHNE_DISABLE_AUTH`로 무인증(기본 자동 토큰을 끄지 말 것, `specs/08`).
- ❌ 코드에 타겟/시크릿 하드코딩(설정 경유).

## Golden Test 매핑
- **GT-config** (`tests/unit/test_config.py`): TARGETS JSON 문자열 파싱 → dict, 손상 입력(깨진 JSON·객체 아님) 시 경고+`{}` 폴백. ALLOW_ORIGINS 파싱은 아직 이 라벨로 단언하지 않는다.
- 관련 등록 GT: GT-public-url-config·GT-url-validation(`PUBLIC_URL`), GT-disable-tunnel, GT-ratelimit, GT-retention, GT-ui-toggle(`ENABLE_UI`).
