"""설정 해석 단위 테스트 (specs/05) — GT-config."""
import logging

import pytest

from arachne.config import Settings


@pytest.mark.parametrize(("raw", "expected", "warns"), [
    ("", {}, False),
    ('{"shop.example.com": {"stage": "script"}}', {"shop.example.com": {"stage": "script"}}, False),
    ("{bad json", {}, True),        # 깨진 JSON — 조용히 비지 않고 경고
    ("[1, 2]", {}, True),           # 객체가 아님 — 경고
])
def test_targets_parse_warns_on_invalid_GT_config(
    raw: str, expected: dict, warns: bool, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """GT-config: TARGETS 가 JSON 객체가 아니면 {}(대상 없음)로 두고 경고를 남긴다."""
    monkeypatch.setenv("TARGETS", raw)
    with caplog.at_level(logging.WARNING, logger="arachne.config"):
        assert Settings().TARGETS == expected
    assert any("TARGETS" in r.getMessage() for r in caplog.records) is warns
