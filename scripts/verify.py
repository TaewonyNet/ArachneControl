#!/usr/bin/env python3
"""아라크네 완료 게이트 (OS 무관).

'done'의 유일한 객관적 정의. 실행:  uv run python scripts/verify.py
exit 0 = Phase DoD 충족. 그 외 = 미충족(사유 출력).

bash/Make 비의존(순수 파이썬 + `python -m`)이라 Windows/macOS/Linux 동일 동작.
자기보고(progress의 'green')를 신뢰하지 않고 사실만 검사한다.
"""
from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "arachne"
TESTS = ROOT / "tests"
MANIFEST = ROOT / "scripts" / "units.json"

PASS, FAIL = "PASS", "FAIL"
results: list[tuple[str, str, str]] = []  # (status, check, detail)


def record(status: str, check: str, detail: str = "") -> None:
    results.append((status, check, detail))


def run(label: str, args: list[str]) -> bool:
    """현재 인터프리터(`uv run`이 제공한 venv)로 도구를 실행한다."""
    print(f"\n$ {' '.join(args)}")
    proc = subprocess.run([sys.executable, "-m", *args], cwd=ROOT)
    ok = proc.returncode == 0
    record(PASS if ok else FAIL, label, f"exit={proc.returncode}")
    return ok


def run_external(label: str, args: list[str], *, skip_if_missing: bool = False) -> bool:
    """외부 도구(예: bun)를 직접 실행. dev/CI 스텝(Python 런타임 무관)."""
    tool = args[0]
    if skip_if_missing and shutil.which(tool) is None:
        print(f"\n$ {' '.join(args)}  → skipped ({tool} 미설치)")
        record(PASS, label, f"skipped({tool} 없음)")
        return True
    print(f"\n$ {' '.join(args)}")
    proc = subprocess.run(args, cwd=ROOT)
    ok = proc.returncode == 0
    record(PASS if ok else FAIL, label, f"exit={proc.returncode}")
    return ok


def _decorator_has_require_admin(dec: ast.Call) -> bool:
    for kw in dec.keywords:
        if kw.arg == "dependencies":
            for n in ast.walk(kw.value):
                if isinstance(n, ast.Name) and n.id == "require_admin":
                    return True
    return False


def _blanket_guarded_modules() -> set[str]:
    """main.py를 실제로 읽어 require_admin 의존성으로 include되는 라우터의 모듈을 도출.
    (하드코딩 대신 main.py에서 확인 → include의 가드가 빠지면 false-pass 방지)."""
    main_py = SRC / "main.py"
    try:
        tree = ast.parse(main_py.read_text(encoding="utf-8"))
    except Exception:
        return set()
    alias_to_mod: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and ".api.v1." in node.module:
            mod = node.module.rsplit(".", 1)[-1] + ".py"
            for n in node.names:
                alias_to_mod[n.asname or n.name] = mod
    guarded: set[str] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "include_router" and node.args
                and isinstance(node.args[0], ast.Name)):
            has_admin = any(
                kw.arg == "dependencies" and any(
                    isinstance(x, ast.Name) and x.id == "require_admin" for x in ast.walk(kw.value)
                ) for kw in node.keywords
            )
            if has_admin and node.args[0].id in alias_to_mod:
                guarded.add(alias_to_mod[node.args[0].id])
    return guarded


def check_generated_fresh() -> None:
    """생성물 신선도: docs/generated/commands.d.ts 가 gen_dts() 최신과 일치(드리프트 적발)."""
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import gen_dts  # type: ignore
        expected = gen_dts.gen_dts().strip()
    except Exception as e:
        record(FAIL, "생성물 신선도(commands.d.ts)", f"gen_dts 실패: {e}")
        return
    path = ROOT / "docs" / "generated" / "commands.d.ts"
    actual = path.read_text(encoding="utf-8").strip() if path.exists() else ""
    if actual == expected:
        record(PASS, "생성물 신선도(commands.d.ts)", "최신")
    else:
        record(FAIL, "생성물 신선도(commands.d.ts)", "stale — `uv run python scripts/gen_dts.py` 필요")


def _assert_is_strong(a: ast.Assert) -> bool:
    """비교(==,in,<…)·호출(isinstance 등)이 포함되면 강한 단언으로 본다."""
    for n in ast.walk(a.test):
        if isinstance(n, (ast.Compare, ast.Call)):
            return True
    return False


def _is_pytest_raises_call(call: ast.Call) -> bool:
    """정확히 `pytest.raises(...)` 또는 `from pytest import raises`발 `raises(...)`만 인정.
    (느슨한 substring 매칭은 이름에 우연히 'raises'가 들어간 무관 컨텍스트매니저까지
    강한 단언으로 오판정할 수 있다 — 정밀도 갭)."""
    f = call.func
    if isinstance(f, ast.Attribute) and f.attr == "raises":
        return isinstance(f.value, ast.Name) and f.value.id == "pytest"
    if isinstance(f, ast.Name) and f.id == "raises":
        return True
    return False


def _func_has_raises(node: ast.AST) -> bool:
    return any(
        isinstance(w, ast.withitem) and isinstance(w.context_expr, ast.Call)
        and _is_pytest_raises_call(w.context_expr)
        for n in ast.walk(node) if isinstance(n, (ast.With, ast.AsyncWith))
        for w in n.items
    )


def _func_is_strong(node: ast.AST) -> bool:
    """함수가 강한 단언(비교/호출) 또는 pytest.raises를 1개 이상 갖는가."""
    if _func_has_raises(node):
        return True
    return any(_assert_is_strong(n) for n in ast.walk(node) if isinstance(n, ast.Assert))


def _iter_test_funcs():
    """(파일명, 함수노드) — tests/의 모든 테스트 함수."""
    if not TESTS.exists():
        return
    for p in TESTS.rglob("test_*.py"):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield p.name, node


def check_weak_assertions() -> None:
    """약한-단언 린트: GT 라벨 테스트는 강한 단언(비교/호출/raises)을 1개 이상 가져야.
    (assert가 있는데 전부 bare-truthy면 '약한 테스트'로 적발 — 거짓 green 클래스 예방)."""
    weak: list[str] = []
    for fname, node in _iter_test_funcs():
        doc = ast.get_docstring(node) or ""
        if "GT" not in node.name and "GT-" not in doc:
            continue
        asserts = [n for n in ast.walk(node) if isinstance(n, ast.Assert)]
        if not asserts and not _func_has_raises(node):
            continue  # 단언 자체가 없으면 별개(여기선 약함 판정 아님)
        if not _func_is_strong(node):
            weak.append(f"{fname}::{node.name}")
    if weak:
        record(FAIL, "약한-단언 린트", "강한 단언 없음: " + ", ".join(weak[:8]))
    else:
        record(PASS, "약한-단언 린트", "GT 테스트 모두 강한 단언 보유")


def check_gt_mapping(manifest: dict) -> None:
    """GT 매핑 깊이: 각 golden_test id가 '강한 단언을 가진 실제 테스트 함수'의
    이름/도크에 매핑되는지(라벨이 빈/엉뚱한 곳에만 있는 것 적발 — 추적성 맹점 G)."""
    labeled_strong: list[str] = []
    for _fname, node in _iter_test_funcs():
        if _func_is_strong(node):
            labeled_strong.append(node.name + " " + (ast.get_docstring(node) or ""))
    unmapped = [gt for gt in manifest["golden_tests"]
                if not any(gt in lab for lab in labeled_strong)]
    if unmapped:
        record(FAIL, "GT 매핑 깊이", "강단언 테스트에 미매핑: " + ", ".join(unmapped))
    else:
        record(PASS, "GT 매핑 깊이", "모든 GT-id가 강단언 테스트에 매핑")


def _check_bundle_fresh(label: str, fmt: str, built: Path) -> None:
    import tempfile
    src = SRC / "client" / "ts" / "loader.ts"
    tmp = Path(tempfile.gettempdir()) / f"loader_freshcheck_{fmt}.js"
    proc = subprocess.run(
        ["bun", "build", str(src), "--outfile", str(tmp), "--target", "browser", "--format", fmt],
        cwd=ROOT, capture_output=True,
    )
    if proc.returncode != 0:
        record(FAIL, label, "bun build 실패")
        return
    a = tmp.read_text(encoding="utf-8") if tmp.exists() else ""
    b = built.read_text(encoding="utf-8") if built.exists() else ""
    tmp.unlink(missing_ok=True)
    if a == b:
        record(PASS, label, "최신")
    else:
        record(FAIL, label, "stale — `bash scripts/build_client.sh` 필요")


def check_loader_fresh() -> None:
    """loader.v2.js·loader.v2.iife.js 빌드 신선도: loader.ts 재빌드본과 체크인본 일치
    (rebuild 깜빡 적발). bun 없으면 skip — 사람이 '재빌드 기억'할 필요 없게 게이트가
    강제(무유지보수). iife 산출물은 인라인 북마크릿(D-csp-script-src) 임베딩용."""
    if shutil.which("bun") is None:
        record(PASS, "loader.v2.js 빌드 신선도", "skipped(bun 없음)")
        record(PASS, "loader.v2.iife.js 빌드 신선도", "skipped(bun 없음)")
        return
    _check_bundle_fresh("loader.v2.js 빌드 신선도", "esm", SRC / "client" / "loader.v2.js")
    _check_bundle_fresh("loader.v2.iife.js 빌드 신선도", "iife", SRC / "client" / "loader.v2.iife.js")


def check_endpoint_auth(manifest: dict) -> None:
    """엔드포인트는 require_admin 보호 또는 public_routes 명시여야 한다.
    GET도 포함(★ 정밀화) — 그렇지 않으면 `/agent/session`·`/agent/recipes`류
    admin 전용 GET에서 require_admin이 실수로 빠져도 게이트가 못 잡는다.
    공개 GET(로더·비콘·폴링 채널)은 op 비밀성 기반 설계이므로 public_routes에
    명시적으로 화이트리스트(specs/08 §7)."""
    public = set(manifest.get("public_routes", []))
    blanket = _blanket_guarded_modules()  # main.py에서 실제 확인(하드코딩 아님)
    mutating = {"post", "put", "delete", "patch", "get"}
    api_dir = SRC / "api" / "v1"
    offenders: list[str] = []
    for f in sorted(api_dir.glob("*.py")):
        try:
            tree = ast.parse(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        guarded_module = f.name in blanket
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute)):
                    continue
                if dec.func.attr not in mutating or not dec.args:
                    continue
                arg0 = dec.args[0]
                if not isinstance(arg0, ast.Constant) or not isinstance(arg0.value, str):
                    continue
                path = arg0.value
                if guarded_module or _decorator_has_require_admin(dec) or path in public:
                    continue
                offenders.append(f"{f.name}:{dec.func.attr.upper()} {path}")
    if offenders:
        record(FAIL, "엔드포인트 인증 가드", "무인증 mutating: " + ", ".join(offenders))
    else:
        record(PASS, "엔드포인트 인증 가드", f"mutating 라우트 모두 보호/화이트리스트(public={len(public)})")


def check_ui_fresh() -> None:
    """관리 UI 산출물이 원본과 같은가 — (1) actions.gen.d.ts 가 지금 Pydantic 모델의 생성 결과와 같고,
    (2) 체크인된 ui/schema.js·app.js 가 지금 ts 를 tsc 로 낸 결과와 같은가. 다르면 scripts/build_client.sh."""
    import tempfile
    sys.path.insert(0, str(ROOT / "scripts"))
    import gen_ui_types  # noqa: E402  (scripts/ — 게이트 전용 import)

    gen = SRC / "ui" / "ts" / "actions.gen.d.ts"
    ok_types = gen.exists() and gen.read_text(encoding="utf-8") == gen_ui_types.gen()
    record(PASS if ok_types else FAIL, "UI 액션 타입(생성) 신선도",
           "domain/actions.py 와 일치" if ok_types else "다름 — scripts/build_client.sh 로 재생성")
    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.run(["bun", "x", "tsc", "-p", "src/arachne/ui/ts/tsconfig.app.json", "--outDir", tmp],
                              cwd=ROOT, capture_output=True, text=True)
        if proc.returncode != 0:
            record(FAIL, "UI 스크립트(tsc) 빌드", proc.stdout[-800:] + proc.stderr[-400:])
            return
        stale = [n for n in ("schema.js", "app.js")
                 if (Path(tmp) / n).read_bytes() != (SRC / "ui" / n).read_bytes()]
    record(FAIL if stale else PASS, "UI 스크립트 빌드 신선도",
           ("재빌드 필요: " + ", ".join(stale)) if stale else "ui/schema.js·app.js = tsc 결과")


def check_ui_token_persist() -> None:
    """향후 검증(specs/17 §6): WebUI는 ADMIN_TOKEN을 localStorage에 영속해 재방문 시
    복원·자동 첨부해야 한다(외부 노출 시 1회 입력). URL `?token=`만 읽고 끝나는 휘발성
    구현으로의 회귀를 적발한다. 토큰 운반은 컨트롤러(WebUI)에만 — 북마크릿/로더엔 금지."""
    app_ts = SRC / "ui" / "ts" / "app.ts"
    if not app_ts.exists():
        record(FAIL, "WebUI 토큰 영속", "ui/ts/app.ts 부재")
        return
    text = app_ts.read_text(encoding="utf-8", errors="ignore")
    needed = ["arachne_admin_token", "localStorage", "tokHeaders", "X-Admin-Token"]
    missing = [n for n in needed if n not in text]
    if missing:
        record(FAIL, "WebUI 토큰 영속", "누락: " + ", ".join(missing))
        return
    # 저장(setItem)·복원(getItem) 양방향이 모두 있어야 영속이 성립
    if "setItem" not in text or "getItem" not in text:
        record(FAIL, "WebUI 토큰 영속", "setItem/getItem 양방향 미충족")
        return
    # 토큰은 헤더로만 — 주소(?token=)에 실으면 접근 로그·브라우저 기록에 남는다(감사 L2)
    if "'token=' +" in text or '"token=" +' in text:
        record(FAIL, "WebUI 토큰 영속", "토큰을 주소(?token=)에 붙이는 코드가 있음 — 헤더로만 보낼 것")
        return
    record(PASS, "WebUI 토큰 영속", "localStorage 저장·복원 + X-Admin-Token 헤더 첨부")


def check_auth_secure_default() -> None:
    """향후 검증(specs/08 §5, D-auth-token): 관리 인증이 fail-open이면 안 된다. require_admin은
    raw ADMIN_TOKEN이 아니라 effective token(설정값 또는 자동 생성)을 검사하고, 명시적
    DISABLE_AUTH 옵션만 무인증을 허용한다."""
    deps = SRC / "api" / "deps.py"
    if not deps.exists():
        record(FAIL, "인증 secure-by-default", "api/deps.py 부재")
        return
    text = deps.read_text(encoding="utf-8")
    if "effective_admin_token" not in text:
        record(FAIL, "인증 secure-by-default", "effective_admin_token 부재(fail-open 추정)")
        return
    # 프로덕션 인증 코드가 테스트 환경을 탐지해 인증을 우회하면 안 된다(백도어 금지).
    sniff = [s for s in ("PYTEST_CURRENT_TEST", "sys.modules", '"pytest"', "'pytest'") if s in text]
    if sniff:
        record(FAIL, "인증 secure-by-default", "테스트 환경 탐지 백도어: " + ", ".join(sniff))
        return
    try:
        tree = ast.parse(text)
    except Exception as e:
        record(FAIL, "인증 secure-by-default", f"파싱 실패: {e}")
        return
    fn = next((n for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "require_admin"),
              None)
    if fn is None:
        record(FAIL, "인증 secure-by-default", "require_admin 없음")
        return
    refs = {(n.id if isinstance(n, ast.Name) else n.attr)
            for n in ast.walk(fn) if isinstance(n, (ast.Name, ast.Attribute))}
    if "effective_admin_token" not in refs:
        record(FAIL, "인증 secure-by-default", "require_admin이 effective token 미경유(fail-open)")
        return
    if "DISABLE_AUTH" not in (SRC / "config.py").read_text(encoding="utf-8"):
        record(FAIL, "인증 secure-by-default", "DISABLE_AUTH opt-out 설정 부재")
        return
    record(PASS, "인증 secure-by-default", "effective token 경유 + DISABLE_AUTH opt-out")


def check_no_dead_hmac() -> None:
    """향후 검증(specs/08 §6, D-hmac-drop): 검증 없는 死코드(HMAC_SECRET·sig 필드) 부재 강제."""
    bad: list[str] = []
    cfg = (SRC / "config.py").read_text(encoding="utf-8")
    if "HMAC_SECRET" in cfg:
        bad.append("config.py:HMAC_SECRET")
    sch = (SRC / "domain" / "schemas.py").read_text(encoding="utf-8")
    if re.search(r"^\s*sig\s*:", sch, re.MULTILINE):
        bad.append("schemas.py:sig(필드)")
    # serializer 등으로 sig 死필드를 부활(예: data["sig"]=None)시키는 것도 금지
    if '"sig"' in sch or "'sig'" in sch:
        bad.append("schemas.py:sig(부활)")
    if bad:
        record(FAIL, "HMAC 死코드 제거", "잔존: " + ", ".join(bad))
    else:
        record(PASS, "HMAC 死코드 제거", "HMAC_SECRET·sig 필드 없음")


def check_token_not_in_client() -> None:
    """향후 검증(specs/17 §6 Negative): ADMIN_TOKEN/토큰 키가 클라이언트 산출물(북마크릿·
    로더 등 타겟 페이지 컨텍스트로 전달되는 자산)에 절대 임베드되면 안 된다. 북마크릿은 타겟
    사이트에서 실행되므로 토큰이 박히면 그 사이트로 유출 → 토큰은 컨트롤러(WebUI)에만."""
    leaks: list[str] = []
    client = SRC / "client"
    scan: list[Path] = list(client.rglob("*.js")) + list(client.rglob("*.html")) if client.exists() else []
    for f in scan:
        text = f.read_text(encoding="utf-8", errors="ignore")
        for needle in ("arachne_admin_token", "ADMIN_TOKEN"):
            if needle in text:
                leaks.append(f"{f.name}:{needle}")
    # 북마크릿 빌더(identity.py)에 WebUI 토큰 키가 새어들면 안 됨
    ident = SRC / "api" / "v1" / "identity.py"
    if ident.exists() and "arachne_admin_token" in ident.read_text(encoding="utf-8", errors="ignore"):
        leaks.append("identity.py:arachne_admin_token")
    if leaks:
        record(FAIL, "토큰 클라 비유출", "유출: " + ", ".join(leaks))
    else:
        record(PASS, "토큰 클라 비유출", "북마크릿/로더에 admin 토큰 미임베드")


def check_mcp_allowlist_enforced() -> None:
    """향후 검증(specs/18 §4): MCP run_recipe가 host allowlist를 반드시 통과해야 한다.
    allowlist 참조 없는 우회 실행 경로 추가를 자동 적발(S0 핵심 가드)."""
    tools = SRC / "adapters" / "mcp" / "tools.py"
    if not tools.exists():
        record(FAIL, "MCP allowlist 강제", "adapters/mcp/tools.py 부재 — 미구현")
        return
    try:
        tree = ast.parse(tools.read_text(encoding="utf-8"))
    except Exception as e:
        record(FAIL, "MCP allowlist 강제", f"파싱 실패: {e}")
        return
    run_fn = next(
        (n for n in ast.walk(tree)
         if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "run_recipe"),
        None,
    )
    if run_fn is None:
        record(FAIL, "MCP allowlist 강제", "run_recipe 함수 없음")
        return
    # run_recipe 본문이 allowlist(직접 또는 host_allowed 헬퍼)를 참조하는가
    refs = {
        (n.id if isinstance(n, ast.Name) else n.attr)
        for n in ast.walk(run_fn) if isinstance(n, (ast.Name, ast.Attribute))
    }
    # _host_ok(설정 목록을 더하는 얇은 래퍼)는 그 본문이 host_allowed 를 부를 때만 인정한다.
    wrapper = next(
        (n for n in ast.walk(tree)
         if isinstance(n, ast.FunctionDef) and n.name == "_host_ok"),
        None,
    )
    wrapper_ok = wrapper is not None and any(
        isinstance(n, ast.Name) and n.id == "host_allowed" for n in ast.walk(wrapper)
    )
    if {"MCP_HOST_ALLOWLIST", "host_allowed"} & refs or ("_host_ok" in refs and wrapper_ok):
        record(PASS, "MCP allowlist 강제", "run_recipe가 allowlist 검사 경유")
    else:
        record(FAIL, "MCP allowlist 강제", "run_recipe가 allowlist 미참조(우회 경로)")


LARGE_TEST_BUDGET = 25  # docs/TESTING.md §3 — large(e2e, live 제외) 상한


def check_large_test_budget() -> None:
    """docs/TESTING.md §3: e2e(브라우저) 테스트 수 상한. 넘으면 아래층으로 내릴 것부터 찾는다."""
    n = 0
    for p in (TESTS / "e2e").glob("test_*.py"):
        if "live" in p.name:
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        n += sum(1 for node in tree.body
                 if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"))
    ok = n <= LARGE_TEST_BUDGET
    record(PASS if ok else FAIL, "large 테스트 예산", f"{n}/{LARGE_TEST_BUDGET} (docs/TESTING.md)")


def check_mcp_no_script() -> None:
    """향후 검증(specs/18 §0·§4): MCP 도구 표면에 script/eval 미노출."""
    mcp_dir = SRC / "adapters" / "mcp"
    if not mcp_dir.exists():
        record(FAIL, "MCP script 미노출", "adapters/mcp 부재 — 미구현")
        return
    bad: list[str] = []
    for f in mcp_dir.rglob("*.py"):
        text = f.read_text(encoding="utf-8", errors="ignore")
        for forbidden in ("eval(", "exec(", "new Function"):
            if forbidden in text:
                bad.append(f"{f.name}:{forbidden}")
    if bad:
        record(FAIL, "MCP script 미노출", "금지 토큰: " + ", ".join(bad))
    else:
        record(PASS, "MCP script 미노출", "eval/exec/new Function 없음")


def check_mcp_concurrency_guard() -> None:
    """향후 검증(specs/18 §4·§7.1): S1 도구가 동시성·rate·TTL 가드 상수를 강제하고
    connect/action/disconnect 라이프사이클을 제공해야 한다(S3 팬아웃 차단)."""
    tools = SRC / "adapters" / "mcp" / "tools.py"
    if not tools.exists():
        record(FAIL, "MCP 동시성/rate/TTL 가드", "adapters/mcp/tools.py 부재 — 미구현")
        return
    text = tools.read_text(encoding="utf-8")
    needed = ["MCP_MAX_CONCURRENT", "MCP_ACTION_MIN_INTERVAL_S", "MCP_OP_TTL_S"]
    missing = [n for n in needed if n not in text]
    if missing:
        record(FAIL, "MCP 동시성/rate/TTL 가드", "S1 가드 상수 미참조: " + ", ".join(missing))
        return
    try:
        tree = ast.parse(text)
    except Exception as e:
        record(FAIL, "MCP 동시성/rate/TTL 가드", f"파싱 실패: {e}")
        return
    funcs = {
        n.name for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    lifecycle = {"connect", "action", "disconnect"}
    if not lifecycle <= funcs:
        record(FAIL, "MCP 동시성/rate/TTL 가드",
               "라이프사이클 누락: " + ", ".join(sorted(lifecycle - funcs)))
        return
    record(PASS, "MCP 동시성/rate/TTL 가드", "상한·rate·TTL 상수 강제 + connect/action/disconnect")


def check_no_asgitransport_stored_fakegreen() -> None:
    """ASGITransport+stored 가짜green 적발(★ D1, specs/07): `httpx.ASGITransport(app=app)`는
    lifespan(init_db+worker)을 기동하지 않는다. 같은 테스트 함수가 `TestClient(`나
    `LifespanManager`(lifespan 기동 경로) 없이 ASGITransport만 쓰면서 `status == "stored"`류
    등가 비교를 단언하면, 워커가 전혀 돌지 않아도 우연히 통과하거나 원인 불명 실패로
    남는 구조적 함정이다. 정적으로 그 조합을 적발한다."""
    offenders: list[str] = []
    for fname, node in _iter_test_funcs():
        dump = ast.dump(node)
        if "ASGITransport" not in dump:
            continue
        if "TestClient" in dump or "LifespanManager" in dump:
            continue  # 같은 함수가 lifespan 기동 경로도 쓰면 안전
        for n in ast.walk(node):
            if not (isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], ast.Eq)):
                continue
            sides = [n.left, n.comparators[0]]
            if any(isinstance(s, ast.Constant) and s.value == "stored" for s in sides):
                offenders.append(f"{fname}::{node.name}")
                break
    if offenders:
        record(FAIL, "ASGITransport+stored 가짜green", "lifespan 미기동인데 stored 등가단언: " + ", ".join(offenders[:8]))
    else:
        record(PASS, "ASGITransport+stored 가짜green", "위반 없음(D1 함정 미검출)")


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    # (1) 단위 스킵 적발 — 매니페스트 모듈 실재 확인
    for unit in manifest["units"]:
        mod = SRC / unit["module"]
        exists = mod.exists()
        crit = unit.get("critical", False)
        if exists:
            record(PASS, f"unit {unit['id']} 모듈", unit["module"])
        else:
            record(FAIL, f"unit {unit['id']} 모듈 누락" + (" [CRITICAL]" if crit else ""), unit["module"])

    # (2) Golden Test 추적성 — 각 GT-id가 테스트 코드에 라벨로 존재
    test_blob = ""
    if TESTS.exists():
        for p in TESTS.rglob("test_*.py"):
            test_blob += p.read_text(encoding="utf-8", errors="ignore")
    for gt in manifest["golden_tests"]:
        if gt in test_blob:
            record(PASS, f"Golden Test {gt} 라벨", "tests/")
        else:
            record(FAIL, f"Golden Test {gt} 미라벨", "테스트 함수/도크에 GT-id 명시 필요")

    # (3) 허위 테스트 휴리스틱 — assert 밀도 하한
    assert_count = test_blob.count("assert")
    floor = manifest.get("min_assert_count", 0)
    record(PASS if assert_count >= floor else FAIL,
           f"assert 밀도(>= {floor})", f"실측={assert_count}")

    # (3b) 향후 검증 — 표준 강제(보안·드리프트·테스트 품질)
    check_endpoint_auth(manifest)       # 무인증 mutating 엔드포인트 적발
    check_generated_fresh()             # commands.d.ts 생성물 stale 적발
    check_weak_assertions()             # GT 테스트 약한-단언 적발
    check_gt_mapping(manifest)          # GT-id ↔ 강단언 테스트 매핑 깊이
    check_loader_fresh()                # loader.v2.js 빌드 신선도(bun 없으면 skip)
    check_auth_secure_default()         # 관리 인증 fail-open 금지(specs/08 §5, Jupyter식)
    check_no_dead_hmac()                # HMAC_SECRET·sig 死코드 제거(specs/08 §6)
    check_ui_token_persist()            # WebUI ADMIN_TOKEN localStorage 영속(specs/17 §6)
    check_token_not_in_client()         # 토큰을 북마크릿/로더에 미임베드(specs/17 §6 Negative)
    check_mcp_allowlist_enforced()      # MCP run_recipe host allowlist 강제(specs/18 S0)
    check_large_test_budget()           # e2e 테스트 수 상한(docs/TESTING.md)
    check_mcp_no_script()               # MCP 표면 script/eval 미노출(specs/18 경계)
    check_mcp_concurrency_guard()       # MCP S1 동시성·rate·TTL 가드(specs/18 §7.1)
    check_no_asgitransport_stored_fakegreen()  # ASGITransport+stored 가짜green 적발(D1, specs/07)

    # (4) 실제 실행 — 거짓 green 차단 (pytest/ruff/mypy)
    # 파일 단위 병렬(pytest-xdist): 같은 파일은 한 워커에 — 파일별 모듈 픽스처(서버·고정 DB 파일)를 공유하므로.
    run("pytest", ["pytest", "-q", "-n", "auto", "--dist", "loadfile"])
    run("ruff", ["ruff", "check", "src", "tests"])
    run("mypy", ["mypy", "src"])
    # (4b) JS — 개발 의존성(happy-dom·typescript, bun.lock 고정) → 로더 타입 검사 → 단위테스트
    #      (genSelector·buildStep + DOM 액션을 실제 튜토리얼 상점에서). bun 없으면 skip.
    if run_external("bun install(JS 개발 의존성)", ["bun", "install", "--frozen-lockfile"],
                    skip_if_missing=True) and shutil.which("bun"):
        # loader.ts 가 import 하는 commands.d.ts 는 생성물이라 ts/ 에선 gitignore — 체크인 원본을 놓는다
        # (build_client.sh 2단계와 같음). 새로 받은 저장소(CI)에서도 tsc 가 돌게.
        shutil.copyfile(ROOT / "docs" / "generated" / "commands.d.ts", SRC / "client" / "ts" / "commands.d.ts")
        run_external("tsc(로더 타입 검사)",
                     ["bun", "x", "tsc", "-p", "src/arachne/client/ts/tsconfig.json"])
        # 관리 UI: 칸 정의는 엄격 검사(서버 Pydantic 에서 생성한 타입과 대조), 앱은 기본 검사.
        run_external("tsc(UI 칸 정의 — 서버 모델 대조)",
                     ["bun", "x", "tsc", "-p", "src/arachne/ui/ts/tsconfig.json"])
        check_ui_fresh()
    run_external("bun test(JS 단위)", ["bun", "test", "src/arachne/client/ts", "src/arachne/ui/ts"],
                 skip_if_missing=True)

    # 요약
    fails = [r for r in results if r[0] == FAIL]
    print("\n" + "=" * 60)
    for status, check, detail in results:
        mark = "OK " if status == PASS else "XX "
        print(f"  {mark}{check}" + (f"  ({detail})" if detail else ""))
    print("=" * 60)
    if fails:
        print(f"\n❌ VERIFY FAIL — {len(fails)}건 미충족. 'done'/VERSION 승격 금지.")
        return 1
    print("\n✅ VERIFY OK — DoD 충족. VERSION 승격 가능(이 출력을 progress에 첨부).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
