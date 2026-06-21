# Changelog

이 프로젝트의 주요 변경 사항을 기록합니다.
형식은 [Keep a Changelog](https://keepachangelog.com/ko/1.1.0/)를 따르며,
버전은 [유의적 버전(SemVer)](https://semver.org/lang/ko/) `MAJOR.MINOR.PATCH`를 사용합니다.
- **MAJOR**: 비호환(breaking) 변경 · **MINOR**: 하위호환 기능 추가 · **PATCH**: 하위호환 버그 수정.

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

[1.0.0]: https://github.com/TaewonyNet/ArachneControl/releases/tag/v1.0.0
