"""커맨드 계약 단위 테스트 (v2-A).

Golden Test 커버리지:
- GT-cmd : 커맨드 Pydantic 검증 (유효/무효)
- GT-dts : gen_dts() TypeScript 타입 선언 생성
"""
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

# src/ 경로 등록
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from arachne.domain.commands import (
    BeaconCmd,
    CollectCmd,
    OnClickCmd,
    parse_command,
)


# ---------------------------------------------------------------------------
# GT-cmd : 커맨드 Pydantic 검증
# ---------------------------------------------------------------------------


class TestParseCommand:
    """GT-cmd: 유효 커맨드 파싱 성공 + 무효 커맨드 ValidationError."""

    def test_collect_valid(self) -> None:
        """GT-cmd: collect 커맨드 정상 파싱."""
        cmd = parse_command({"cmd": "collect", "selector": "#title", "fields": ["text", "href"]})
        assert isinstance(cmd, CollectCmd)
        assert cmd.cmd == "collect"
        assert cmd.selector == "#title"
        assert cmd.fields == ["text", "href"]

    def test_beacon_valid(self) -> None:
        """GT-cmd: beacon 커맨드 정상 파싱."""
        cmd = parse_command({"cmd": "beacon", "to": "/api/track.js", "data": {"k": "v"}})
        assert isinstance(cmd, BeaconCmd)
        assert cmd.cmd == "beacon"
        assert cmd.to == "/api/track.js"
        assert cmd.data == {"k": "v"}

    def test_on_click_with_nested_collect(self) -> None:
        """GT-cmd: on-click 커맨드 + 중첩 collect 재귀 파싱."""
        raw = {
            "cmd": "on-click",
            "selector": "#btn",
            "then": [
                {"cmd": "collect", "selector": ".row", "fields": ["title"]},
                {"cmd": "beacon", "to": "/ping.js", "data": {}},
            ],
        }
        cmd = parse_command(raw)
        assert isinstance(cmd, OnClickCmd)
        assert cmd.cmd == "on-click"
        assert len(cmd.then) == 2
        assert isinstance(cmd.then[0], CollectCmd)
        assert isinstance(cmd.then[1], BeaconCmd)

    def test_all_cmd_literals(self) -> None:
        """GT-cmd: 7개 cmd 리터럴 전부 파싱 성공."""
        cases = [
            {"cmd": "collect", "selector": "a", "fields": []},
            {"cmd": "beacon", "to": "/b.js", "data": {}},
            {"cmd": "on-click", "selector": "#x", "then": []},
            {"cmd": "define-button", "label": "수집", "on": []},
            {"cmd": "sync", "cursor": "2024-01-01T00:00:00Z"},
            {"cmd": "set", "key": "foo", "value": 42},
            {"cmd": "script", "code": "console.log(1)"},
        ]
        for raw in cases:
            result = parse_command(raw)
            assert result.cmd == raw["cmd"]

    def test_invalid_cmd_raises(self) -> None:
        """GT-cmd: 알 수 없는 cmd는 ValidationError."""
        with pytest.raises(ValidationError):
            parse_command({"cmd": "unknown-cmd", "selector": "#x"})

    def test_missing_field_raises(self) -> None:
        """GT-cmd: 필수 필드 누락 시 ValidationError."""
        with pytest.raises(ValidationError):
            # collect에 fields 누락
            parse_command({"cmd": "collect", "selector": "#x"})

    def test_missing_cmd_raises(self) -> None:
        """GT-cmd: cmd 키 자체 없으면 ValidationError."""
        with pytest.raises(ValidationError):
            parse_command({"selector": "#x", "fields": []})

    def test_beacon_missing_to_raises(self) -> None:
        """GT-cmd: beacon에서 to 누락 시 ValidationError."""
        with pytest.raises(ValidationError):
            parse_command({"cmd": "beacon", "data": {"x": 1}})


# ---------------------------------------------------------------------------
# GT-dts : TypeScript .d.ts 생성
# ---------------------------------------------------------------------------


class TestGenDts:
    """GT-dts: gen_dts() 출력 검증 + 파일 생성 확인."""

    def test_gen_dts_not_empty(self) -> None:
        """GT-dts: gen_dts() 출력이 비어 있지 않다."""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "gen_dts",
            Path(__file__).resolve().parents[2] / "scripts" / "gen_dts.py",
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]

        content = mod.gen_dts()
        assert content, "gen_dts()가 빈 문자열을 반환했다"

    def test_gen_dts_contains_all_cmd_literals(self) -> None:
        """GT-dts: 7개 cmd 리터럴 전부 포함."""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "gen_dts",
            Path(__file__).resolve().parents[2] / "scripts" / "gen_dts.py",
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]

        content = mod.gen_dts()
        required_literals = [
            '"collect"',
            '"beacon"',
            '"on-click"',
            '"define-button"',
            '"sync"',
            '"set"',
            '"script"',
        ]
        for lit in required_literals:
            assert lit in content, f"cmd 리터럴 {lit}이 .d.ts에 없다"

    def test_gen_dts_contains_command_union(self) -> None:
        """GT-dts: Command 유니온 타입 선언 포함."""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "gen_dts",
            Path(__file__).resolve().parents[2] / "scripts" / "gen_dts.py",
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]

        content = mod.gen_dts()
        assert "export type Command" in content, "Command 유니온 타입이 .d.ts에 없다"

    def test_gen_dts_writes_file(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """GT-dts: write_dts()가 파일을 생성한다."""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "gen_dts",
            Path(__file__).resolve().parents[2] / "scripts" / "gen_dts.py",
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]

        # _OUTPUT을 tmp_path 내로 교체
        out_path = tmp_path / "commands.d.ts"
        monkeypatch.setattr(mod, "_OUTPUT", out_path)

        result = mod.write_dts()
        assert result == out_path
        assert out_path.exists(), "commands.d.ts 파일이 생성되지 않았다"
        assert out_path.read_text(encoding="utf-8").strip(), "생성된 파일이 비어 있다"

    def test_gen_dts_deterministic(self) -> None:
        """GT-dts: gen_dts()는 결정적 — 동일 출력 두 번."""
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "gen_dts",
            Path(__file__).resolve().parents[2] / "scripts" / "gen_dts.py",
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]

        assert mod.gen_dts() == mod.gen_dts()
