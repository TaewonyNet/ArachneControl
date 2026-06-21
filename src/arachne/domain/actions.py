"""액션 레시피 계약 (specs/17). 교정/실수집의 타입 액션 단일 진실원.

화이트리스트 어휘만 — script/eval 금지(교정 경계). 라이브 파이프도 이 타입으로 통일.
"""
from __future__ import annotations

from typing import Any, Union

from pydantic import BaseModel, Field
from typing_extensions import Annotated, Literal


class ClickAction(BaseModel):
    """요소 클릭(변형 또는 추출 앵커)."""

    action: Literal["click"]
    selector: str


class DragAction(BaseModel):
    """드래그(변형 전용). 셀렉터 또는 좌표."""

    action: Literal["drag"]
    from_sel: str | None = None
    to_sel: str | None = None
    from_xy: list[int] | None = None
    to_xy: list[int] | None = None


class ScrollAction(BaseModel):
    """스크롤. to=bottom|selector 또는 by=px."""

    action: Literal["scroll"]
    to: str | None = None
    by: int | None = None


class HoverAction(BaseModel):
    """호버(하위 노출 등)."""

    action: Literal["hover"]
    selector: str


class WaitAction(BaseModel):
    """대기. ms 또는 until=selector."""

    action: Literal["wait"]
    ms: int | None = None
    until: str | None = None


class SwipeAction(BaseModel):
    """가로/세로 슬라이딩 리스트(캐러셀)를 N회 넘김(변형). 여러 페이지 노출용."""

    action: Literal["swipe"]
    selector: str
    direction: Literal["left", "right", "up", "down"] = "left"
    times: int = 1
    distance: int | None = None


class ExtractAction(BaseModel):
    """목록 추출(terminal)."""

    action: Literal["extract"]
    selector: str
    fields: list[str]


# 판별 유니온 — action 필드로 discriminator
Action = Annotated[
    Union[
        ClickAction,
        DragAction,
        ScrollAction,
        HoverAction,
        WaitAction,
        SwipeAction,
        ExtractAction,
    ],
    Field(discriminator="action"),
]


class _ActionParser(BaseModel):
    root: Action = Field(discriminator="action")  # type: ignore[assignment]


def parse_action(data: dict[str, Any]) -> (
    ClickAction | DragAction | ScrollAction | HoverAction | WaitAction
    | SwipeAction | ExtractAction
):
    """dict → 검증된 Action 인스턴스. 비-화이트리스트(script 등)는 ValidationError."""
    return _ActionParser(root=data).root  # type: ignore[arg-type,return-value]


# 교정에서 허용되는 액션명(경계 명문화)
ALLOWED_ACTIONS = frozenset({"click", "drag", "scroll", "hover", "wait", "swipe", "extract"})
