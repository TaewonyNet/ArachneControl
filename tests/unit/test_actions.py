"""액션 계약 단위 테스트 (specs/17) — 순수 도메인 로직, I/O·브라우저 없음.

Golden Test: GT-action (parse_action 검증). 빠른 단위 레벨 — 화이트리스트 경계·필드.
"""
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from arachne.domain.actions import (  # noqa: E402
    ALLOWED_ACTIONS,
    ClickAction,
    DragAction,
    ExtractAction,
    FetchImageAction,
    HoverAction,
    ReadClipboardAction,
    ScrollAction,
    SwipeAction,
    TypeAction,
    parse_action,
)


def test_parse_each_action_type_GT_action():
    """GT-action: 10개 액션 어휘가 각각 정확한 타입으로 검증된다."""
    assert isinstance(parse_action({"action": "click", "selector": ".x"}), ClickAction)
    assert isinstance(parse_action({"action": "scroll", "to": "bottom"}), ScrollAction)
    assert isinstance(parse_action({"action": "hover", "selector": "#m"}), HoverAction)
    assert parse_action({"action": "wait", "ms": 300}).action == "wait"
    sw = parse_action({"action": "swipe", "selector": "#rail", "times": 3})
    assert isinstance(sw, SwipeAction) and sw.direction == "left" and sw.times == 3
    ex = parse_action({"action": "extract", "selector": "li a", "fields": ["text", "href"]})
    assert isinstance(ex, ExtractAction) and ex.fields == ["text", "href"]
    ty = parse_action({"action": "type", "selector": "textarea", "text": "hi"})
    assert isinstance(ty, TypeAction) and ty.text == "hi" and ty.submit is False
    rc = parse_action({"action": "read_clipboard"})
    assert isinstance(rc, ReadClipboardAction) and rc.action == "read_clipboard"
    fi = parse_action({"action": "fetch_image", "selector": "img.result"})
    assert isinstance(fi, FetchImageAction) and fi.selector == "img.result"


def test_drag_accepts_selectors_or_coords_GT_action():
    """GT-action: drag은 셀렉터 또는 좌표 둘 다 허용."""
    d1 = parse_action({"action": "drag", "from_sel": ".a", "to_sel": ".b"})
    assert isinstance(d1, DragAction) and d1.from_sel == ".a" and d1.to_sel == ".b"
    d2 = parse_action({"action": "drag", "from_xy": [10, 20], "to_xy": [30, 40]})
    assert d2.from_xy == [10, 20] and d2.to_xy == [30, 40]


def test_swipe_defaults_GT_action():
    """GT-action: swipe 기본값(direction=left, times=1)."""
    sw = parse_action({"action": "swipe", "selector": "#c"})
    assert sw.direction == "left" and sw.times == 1 and sw.distance is None


def test_reject_script_and_unknown_GT_action():
    """GT-action: 비-화이트리스트(script/임의 액션)는 ValidationError(교정 경계)."""
    with pytest.raises(ValidationError):
        parse_action({"action": "script", "code": "alert(1)"})
    with pytest.raises(ValidationError):
        parse_action({"action": "navigate", "url": "http://x"})
    assert "script" not in ALLOWED_ACTIONS
    assert ALLOWED_ACTIONS == {
        "click", "drag", "scroll", "hover", "wait", "swipe", "type", "extract",
        "read_clipboard", "fetch_image", "frame_extract", "frame_tour", "observe",
    }


def test_observe_action_GT_action():
    """GT-action: observe 는 인자 없는 읽기 전용 액션(에이전트용 페이지 구조 요약)."""
    assert parse_action({"action": "observe"}).action == "observe"


def test_type_action_submit_flag_GT_action():
    """GT-action: type은 selector·text 필수, submit 기본 False."""
    ty = parse_action({"action": "type", "selector": "#q", "text": "hello", "submit": True})
    assert isinstance(ty, TypeAction) and ty.submit is True
    with pytest.raises(ValidationError):
        parse_action({"action": "type", "selector": "#q"})  # text 누락


def test_fetch_image_requires_selector_GT_action():
    """GT-action: fetch_image는 selector 필수."""
    with pytest.raises(ValidationError):
        parse_action({"action": "fetch_image"})  # selector 누락


def test_extract_requires_fields_GT_action():
    """GT-action: extract는 selector·fields 필수."""
    with pytest.raises(ValidationError):
        parse_action({"action": "extract", "selector": "li a"})  # fields 누락


def test_frame_extract_action_GT_action():
    """GT-action: frame_extract는 url·selector·fields 필수 + wait_ms 기본 6000."""
    fe = parse_action({"action": "frame_extract", "url": "https://ex.com/d/1",
                       "selector": ".item", "fields": ["text"]})
    assert fe.action == "frame_extract" and fe.url == "https://ex.com/d/1"
    assert fe.selector == ".item" and fe.wait_ms == 6000
    with pytest.raises(ValidationError):
        parse_action({"action": "frame_extract", "selector": ".x", "fields": ["text"]})  # url 누락


def test_frame_tour_action_GT_action():
    """GT-action: frame_tour는 urls[]·selector·fields 필수 + dwell_ms/wait_ms 기본값."""
    ft = parse_action({"action": "frame_tour", "urls": ["https://ex.com/a", "https://ex.com/b"],
                       "selector": "h1", "fields": ["text"]})
    assert ft.action == "frame_tour" and ft.urls == ["https://ex.com/a", "https://ex.com/b"]
    assert ft.selector == "h1" and ft.dwell_ms == 1500 and ft.wait_ms == 6000
    with pytest.raises(ValidationError):
        parse_action({"action": "frame_tour", "selector": "h1", "fields": ["text"]})  # urls 누락


def test_parse_steps_validates_all_before_any_GT_action():
    """GT-action: 레시피 단계 목록은 전부 검증된 뒤에만 쓴다 — 하나라도 틀리면 몇 번째인지 알려 주고 실패."""
    import pytest as _pytest

    from arachne.domain.actions import MAX_STEPS, StepsError, parse_steps

    ok = parse_steps([{"action": "click", "selector": "#more"}, {"action": "wait", "ms": 500}])
    assert [s.action for s in ok] == ["click", "wait"]
    with _pytest.raises(StepsError, match="2번째"):
        parse_steps([{"action": "click", "selector": "#a"}, {"action": "script", "code": "x"}])
    with _pytest.raises(StepsError, match="비어"):
        parse_steps([])
    with _pytest.raises(StepsError, match="상한"):
        parse_steps([{"action": "wait", "ms": 1}] * (MAX_STEPS + 1))
