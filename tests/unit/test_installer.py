"""설치기(install/arachne_setup.py)·`arachne` CLI 단위 테스트 — GT-install.

설치기는 `uv run <URL> setup`으로 단독 실행되는 스크립트라 패키지가 아니다 — 경로로 로드한다.
외부 명령(uv·claude)을 부르는 경로는 여기서 다루지 않고(CI install 잡이 실제로 돌린다),
토큰·설정 파일 취급처럼 보안에 걸린 순수 로직만 검증한다.
"""
import importlib.util
import os
import stat
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def setup_mod(tmp_path, monkeypatch):
    monkeypatch.setenv("ARACHNE_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("ARACHNE_SOURCE", raising=False)
    spec = importlib.util.spec_from_file_location("arachne_setup", ROOT / "install" / "arachne_setup.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_installer_is_stdlib_only_GT_install():
    """`uv run <URL>`로 받는 스크립트는 추가 패키지를 내려받지 않는다(PEP 723 dependencies 비어 있음)."""
    text = (ROOT / "install" / "arachne_setup.py").read_text(encoding="utf-8")
    assert "# dependencies = []" in text


def test_user_config_created_private_and_token_kept_GT_install(setup_mod, capsys):
    """GT-install: 설정 파일은 소유자 전용(0600/0700), 재실행해도 토큰 유지, 토큰은 출력 안 함."""
    first = setup_mod.ensure_user_config(8000, True)
    token = first["ADMIN_TOKEN"]
    assert len(token) >= 40
    path = setup_mod.env_path()
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    again = setup_mod.ensure_user_config(8100, False)  # 재실행: 토큰 유지, 나머지 갱신
    assert again["ADMIN_TOKEN"] == token
    assert again["ARACHNE_PORT"] == "8100"
    assert again["ENABLE_MCP"] == "0"
    assert token not in capsys.readouterr().out  # 토큰 값은 화면에 출력하지 않는다


def test_install_spec_sources_GT_install(setup_mod, tmp_path):
    """GT-install: 설치 원본 — 깃 ref 고정·extra 선택·로컬 경로."""
    assert setup_mod.install_spec(None, "v1.4.0", True) == (
        "arachne[mcp] @ git+https://github.com/TaewonyNet/ArachneControl@v1.4.0"
    )
    assert setup_mod.install_spec(None, "main", False).startswith("arachne @ git+")
    local = setup_mod.install_spec(str(tmp_path), "main", True)
    assert local.startswith("arachne[mcp] @ file://")


def test_run_masks_secret_in_echo_GT_install(setup_mod, capsys):
    setup_mod.run([sys.executable, "-c", "pass", "Bearer s3cr3t"], secret="s3cr3t")
    out = capsys.readouterr().out
    assert "s3cr3t" not in out
    assert "****" in out


def test_cli_reads_user_env_without_overriding_GT_install(tmp_path, monkeypatch):
    from arachne import cli

    home = tmp_path / "ah"
    home.mkdir()
    (home / "env").write_text("# c\nADMIN_TOKEN='abc'\nexport ENABLE_MCP=1\nARACHNE_PORT=9\n", encoding="utf-8")
    monkeypatch.setenv("ARACHNE_HOME", str(home))
    monkeypatch.setenv("ARACHNE_PORT", "7")  # 환경 변수가 설정 파일보다 우선
    for k in ("ADMIN_TOKEN", "ENABLE_MCP", "DB_URL"):
        monkeypatch.delenv(k, raising=False)
    cli.apply_user_env()
    assert os.environ["ADMIN_TOKEN"] == "abc"
    assert os.environ["ENABLE_MCP"] == "1"
    assert os.environ["ARACHNE_PORT"] == "7"
    assert os.environ["DB_URL"] == f"sqlite:///{(home / 'arachne.db').as_posix()}"


def test_package_version_matches_version_file_GT_install():
    import arachne

    assert arachne.__version__ == (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def test_cli_serve_no_ui_sets_headless_GT_ui_toggle(tmp_path, monkeypatch):
    """GT-ui-toggle: `arachne serve --no-ui` 는 ENABLE_UI=0 으로 띄운다(설정 파일 값보다 우선)."""
    import sys
    import types

    from arachne import cli

    monkeypatch.setenv("ARACHNE_HOME", str(tmp_path / "ah"))
    monkeypatch.setenv("ENABLE_UI", "1")
    for k in ("ARACHNE_PORT", "DB_URL", "ADMIN_TOKEN", "ENABLE_MCP"):  # CLI 가 쓰는 값 — 끝나면 원래대로
        monkeypatch.delenv(k, raising=False)
    ran = {}
    monkeypatch.setitem(sys.modules, "uvicorn", types.SimpleNamespace(run=lambda *a, **k: ran.update(k)))
    assert cli.main(["serve", "--no-ui", "--port", "8765"]) == 0
    assert os.environ["ENABLE_UI"] == "0" and ran["port"] == 8765


def test_cli_utf8_stdio_on_windows_GT_install(tmp_path, monkeypatch) -> None:
    """GT-install: Windows 에서 출력이 cp1252 여도 `arachne info` 가 한글 때문에 죽지 않는다(CI 실측 회귀)."""
    import io
    import sys

    from arachne import cli

    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    monkeypatch.setattr(cli, "_WINDOWS", True)
    monkeypatch.setenv("ARACHNE_HOME", str(tmp_path / "ah"))
    for k in ("DB_URL", "ARACHNE_PORT", "ENABLE_UI", "ENABLE_MCP", "ADMIN_TOKEN", "MCP_HOST_ALLOWLIST"):
        monkeypatch.delenv(k, raising=False)
    assert cli.main(["info"]) == 0          # 바꾸기 전이면 UnicodeEncodeError
    out.flush()
    assert "설정 파일".encode("utf-8") in out.buffer.getvalue()
