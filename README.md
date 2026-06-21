# 아라크네 (Arachne)

브라우저 세션 기반 **동적 제어형 데이터 수집 시스템**. 서버가 클라이언트(브라우저)의
행동을 원격 통제하는 **명령-수행-보고(Command-Execute-Report)** 패턴.

> 이름: 그리스 신화의 거미 **Arachne** — 브라우저를 거미줄처럼 타겟에 드리워 수집한다.

## 3대 철학
- **Zero-Footprint** — 타겟 백엔드에 직접 부하 금지. 사용자 브라우저 세션 그대로 사용.
- **Dynamic Control** — 수집 로직을 클라이언트에 하드코딩하지 않고 서버가 동적 발행.
- **Decoupled Expansion** — 수집(Client)·제어(API)·저장(Store/Queue) 분리. PoC→확장 무중단.

## 한계 (Limitations) — 읽고 시작할 것

1차 목표는 **내부·소규모 단일 노드** 수집이다. 아래는 결함이 아니라 **의도된 경계**다
(상세·해소 로드맵: [`docs/specs/19_deployment_scaling.md`](docs/specs/19_deployment_scaling.md)).

- **단일 프로세스.** `uvicorn --workers 1`만 지원. 라이브 세션(교정)·인제스트 큐가 **프로세스 메모리**라
  수평 확장 불가·SPOF. → 서비스화 시 Redis/MQ로 외부화(인터페이스 교체).
- **재시작 = 라이브 제어 상태 소실.** 단, **수신된 수집 데이터는 무손실**(write-ahead + reprocess).
- **저장소 기본 SQLite**(단일 노드·단일 라이터). 다중 노드·쓰기 볼륨은 **옵션 PostgreSQL**
  (`DB_URL=postgresql://…` + `arachne[postgres]`). → `docs/specs/30_store.md`.
- **관리 인증은 기본 ON**(Jupyter식): 토큰 미설정 시 기동 시 자동 생성되어 접속 URL이 로그에 찍힌다.
  외부 노출 전 인증을 끄지 말 것. → `docs/specs/08_security_legal.md`.

## 문서 지도 (golbin 구조)
| 경로 | 내용 |
|---|---|
| **`docs/95_MANUAL.md`** | **★ 운영·테스트 매뉴얼(시작·게이트·빌드·기동·스모크·트러블슈팅) — 모든 실행 명령의 단일 출처** |
| `docs/00_ARCHITECTURE.md` | 전체 목표·NFR·컴포넌트·최상위 Contract·결정 |
| `docs/01_REVIEW_PRIORITIES.md` | 3관점 리뷰(아키/개발/사업)·우선순위(P0~P2) |
| `docs/specs/05_config.md` | 설정/환경/타겟 등록 계약 |
| `docs/specs/10..50_*.md` | 모듈별 상세 스펙(입출력 Contract·에러정책·상태관리) |
| `docs/specs/06_observability.md` | 카운터·로깅·status·Runbook |
| `docs/specs/07_testing.md` | 테스트 하네스(lifespan·픽스처·마커·GT라벨) |
| `docs/specs/08_security_legal.md` | 보안 경계·**Jupyter식 토큰 인증**·실타겟(nate) 법적 가드 |
| `docs/specs/19_deployment_scaling.md` | **운영 한계 명시·확장 로드맵**(외부화·마이그레이션) |
| `docs/60_PHASES.md` | Phase별 구현 체크리스트(P0 반영) |
| `docs/70_WORKING_AGREEMENT.md` | 코드/테스트 전략·QA 지침 |
| `docs/80_E2E_SCENARIOS.md` | 구체 동작 예시·실데이터 시드 시나리오 |
| `docs/90_SNIPPETS.md` | 복붙 프롬프트 스니펫·18단계 리뷰 루프 |

## 시작하기 — WebUI

서버를 띄우고 브라우저로 `/ui`만 열면 클릭으로 다 된다(코드·curl 불필요).

```bash
# uv 설치 (없으면)
curl -LsSf https://astral.sh/uv/install.sh | sh

# 의존성 설치 + 서버 기동
uv sync
DB_URL="sqlite:////tmp/arachne.db" uv run uvicorn arachne.main:app --app-dir src --port 8000
# → http://127.0.0.1:8000/ui
```

WebUI 탭: **현황 · 북마크릿 · 교정(액션 레시피) · 사이트 · 데이터 · 로그.**
흐름: 북마크릿 생성 → 대상 페이지에서 클릭 → **교정** 탭에서 액션(click·scroll·swipe…)+추출 레시피
작성·저장 → 자동 수집 → 데이터 확인. 북마크릿은 한 번만 등록하면 영구 사용.

> ⚠️ **실 공개 사이트(네이트 등)는 공개 URL이 필수** — 브라우저 Private Network Access가
> 공개 페이지→localhost 로드를 차단한다. **`ENABLE_TUNNEL=1`로 서버를 띄우면** cloudflared
> 임시 quick tunnel이 자동으로 공개 https URL을 만든다(기본 OFF·로컬 전용. 실측: 실 네이트 수집 성공).
> quick tunnel은 **임시(테스트·HTTPS 구성)용** — 정상 서비스는 고정 HTTPS 인증서 + 인바운드
> (`PUBLIC_URL` 또는 리버스 프록시)가 필요하다. 자세히는 매뉴얼.

> **그 외 모든 작업은 매뉴얼 하나로 일원화 → [`docs/95_MANUAL.md`](docs/95_MANUAL.md)**
> 설치 · 완료 게이트(`scripts/verify.py`) · 테스트 실행 · v2 클라 빌드 · 서버 기동 ·
> curl 스모크 · 실브라우저 수동 검증 · 트러블슈팅. 명령은 전부 거기에 있다(여기서 중복하지 않는다).

**버전**: `VERSION` 파일. 규약은 `docs/60_PHASES.md`.

## License

[MIT](LICENSE) — 상업 이용·수정·재배포 자유(저작권 고지 유지).
