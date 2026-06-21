"""커맨드 계약 (v2-A). 서버 → 클라이언트 타입 프로토콜 단일 진실원.

eval/new Function 금지 — 커맨드는 데이터다.
"""
from __future__ import annotations

from typing import Any, Union

from pydantic import BaseModel, Field
from typing_extensions import Annotated, Literal


class CollectCmd(BaseModel):
    """DOM에서 데이터 추출."""

    cmd: Literal["collect"]
    selector: str
    fields: list[str]


class BeaconCmd(BaseModel):
    """.js/이미지 비콘으로 CORS-free 전송."""

    cmd: Literal["beacon"]
    to: str
    data: dict[str, Any]


class OnClickCmd(BaseModel):
    """엘리먼트 클릭 → 후속 커맨드 실행."""

    cmd: Literal["on-click"]
    selector: str
    then: list["Command"]


class DefineButtonCmd(BaseModel):
    """UI 버튼 생성 + 인터랙티브 수집."""

    cmd: Literal["define-button"]
    label: str
    on: list["Command"]


class SyncCmd(BaseModel):
    """서버 허브 date-delta pull."""

    cmd: Literal["sync"]
    cursor: str


class SetCmd(BaseModel):
    """localStorage JSON array 누적."""

    cmd: Literal["set"]
    key: str
    value: Any


class ScriptCmd(BaseModel):
    """escape-hatch (드물게·CSP 위험)."""

    cmd: Literal["script"]
    code: str


# 판별 유니온 — cmd 필드로 discriminator
Command = Annotated[
    Union[
        CollectCmd,
        BeaconCmd,
        OnClickCmd,
        DefineButtonCmd,
        SyncCmd,
        SetCmd,
        ScriptCmd,
    ],
    Field(discriminator="cmd"),
]

# 재귀 모델 forward-ref 해소
OnClickCmd.model_rebuild()
DefineButtonCmd.model_rebuild()


class _CommandParser(BaseModel):
    """parse_command()용 내부 래퍼."""

    root: Command = Field(discriminator="cmd")  # type: ignore[assignment]


def parse_command(data: dict[str, Any]) -> (
    CollectCmd | BeaconCmd | OnClickCmd | DefineButtonCmd | SyncCmd | SetCmd | ScriptCmd
):
    """dict → 검증된 Command 인스턴스 반환.

    잘못된 cmd 또는 누락 필드는 pydantic.ValidationError를 발생시킨다.
    """
    from pydantic import TypeAdapter

    _adapter: TypeAdapter[Command] = TypeAdapter(Command)  # type: ignore[arg-type]
    return _adapter.validate_python(data)
