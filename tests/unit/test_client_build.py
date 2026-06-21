"""v2-B 클라이언트 빌드 산출물 게이트 테스트.

Golden Test 커버리지:
- GT-interp : 빌드된 loader.v2.js 가 7개 커맨드 핸들러 레지스트리 + _aaq 큐
              드레인을 갖춘 완전한 인터프리터인지 구조 검증.
- GT-build  : 빌드 입력(loader.ts 소스 + 생성 commands.d.ts)이 존재하는지 검증.

설계 주: 게이트는 Python 전용을 유지한다(bun/node 의존 금지). 실제 빌드 재현·
tsc 타입체크·node --check 구문검증은 dev/CI 스텝(scripts/build_client.sh)과
설계자 G2 감사에서 수행한다. 여기서는 체크인된 산출물의 구조 완전성만 가린다.
"""
from pathlib import Path

# 클라이언트 산출물 경로
_CLIENT = Path(__file__).resolve().parents[2] / "src" / "arachne" / "client"
_LOADER_V2 = _CLIENT / "loader.v2.js"
_LOADER_TS = _CLIENT / "ts" / "loader.ts"
_DTS = Path(__file__).resolve().parents[2] / "docs" / "generated" / "commands.d.ts"

# specs/16 §2 커맨드 어휘(7종) — 인터프리터 레지스트리가 전부 다뤄야 한다.
_COMMANDS = ["collect", "beacon", "set", "on-click", "define-button", "sync", "script"]


def test_loader_v2_built_GT_interp() -> None:
    """GT-interp: loader.v2.js 가 존재하고 비자명한 빌드 산출물이다."""
    assert _LOADER_V2.exists(), "loader.v2.js 미빌드 — scripts/build_client.sh 실행 필요"
    body = _LOADER_V2.read_text(encoding="utf-8")
    assert len(body) > 1000, f"산출물이 비정상적으로 작음({len(body)}B) — 빌드 손상 의심"


def test_loader_v2_handler_registry_GT_interp() -> None:
    """GT-interp: 7개 커맨드 핸들러가 dispatch 레지스트리에 모두 등록돼 있다."""
    body = _LOADER_V2.read_text(encoding="utf-8")
    for cmd in _COMMANDS:
        assert f'"{cmd}"' in body or f"{cmd}:" in body, f"핸들러 누락: {cmd}"
    # dispatch 경로(레지스트리 조회) 존재
    assert "dispatchCommand" in body, "dispatch 함수 누락"
    assert "handlers[" in body, "핸들러 레지스트리 조회 누락"


def test_loader_v2_queue_drain_GT_interp() -> None:
    """GT-interp: _aaq 큐를 드레인하고 이후 push를 즉시 dispatch한다."""
    body = _LOADER_V2.read_text(encoding="utf-8")
    assert "_aaq" in body, "_aaq 큐 참조 누락"
    assert "window._aaq.push" in body, "push 오버라이드(즉시 dispatch) 누락"


def test_loader_v2_reads_op_from_script_src_GT_interp() -> None:
    """GT-interp: op/서버오리진을 자기 <script src>에서 파싱(서버 템플릿 주입 無)."""
    body = _LOADER_V2.read_text(encoding="utf-8")
    assert "currentScript" in body, "currentScript 기반 메타 해석 누락"
    assert '"op"' in body or "searchParams" in body, "op 쿼리 파싱 누락"


def test_build_inputs_present_GT_build() -> None:
    """GT-build: 빌드 입력(TS 소스 + 생성 .d.ts)이 존재하고 타입을 import한다."""
    assert _LOADER_TS.exists(), "loader.ts 소스 누락"
    assert _DTS.exists(), "commands.d.ts 미생성 — gen_dts.py 실행 필요(v2-A 갭)"
    ts = _LOADER_TS.read_text(encoding="utf-8")
    assert "Command" in ts and "import" in ts, "loader.ts 가 Command 타입을 import 안 함"
