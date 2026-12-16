"""액션 레시피 계약 (specs/17). 교정/실수집의 타입 액션 단일 진실원.

화이트리스트 어휘만 — script/eval 금지(교정 경계). 라이브 파이프도 이 타입으로 통일.
"""
from __future__ import annotations

from typing import Any, Union
from urllib.parse import urlparse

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


class TypeAction(BaseModel):
    """텍스트 입력(변형). input/textarea/contenteditable에 값을 채운다.

    프레임워크(React 등) 제어 입력도 반영되도록 클라이언트가 네이티브 값 setter +
    input 이벤트 디스패치로 실행한다(specs/17). `submit=True`면 입력 후 대상 요소에
    Enter 키 이벤트를 추가로 디스패치한다(채팅형 UI의 일반적인 전송 트리거).
    """

    action: Literal["type"]
    selector: str
    text: str
    submit: bool = False


class ReadClipboardAction(BaseModel):
    """클립보드 텍스트 읽기(terminal). navigator.clipboard.readText() 결과 반환.

    실험적: 브라우저 clipboard-read 권한이 그 origin에 사전 승인되어 있어야 하고,
    호출 시점에 해당 탭이 포커스 상태(document.hasFocus())여야 한다 — 둘 중 하나라도
    아니면 실패를 회신한다(예외를 던지지 않고 verify.ok=False로 알림). 권한 승인은
    브라우저 네이티브 프롬프트라 자동화가 대신 클릭할 수 없어 사람이 사전에 해둬야 한다.
    """

    action: Literal["read_clipboard"]


class FetchImageAction(BaseModel):
    """이미지 fetch + 서버 업로드(terminal, 실험적). <img> 요소의 (절대 URL로 정규화된)
    `src`를 세션 쿠키 포함(`credentials:"include"`)해서 fetch한 뒤, 원본 바이트를 서버로
    업로드한다.

    로그인 세션에 묶인 이미지(URL만으로는 제3자가 접근 불가)를 가져오는 경로 — 로더가
    이미 인증된 페이지 컨텍스트 안에서 실행되므로 쿠키가 자동으로 실린다. 서버는 받은
    바이트를 op에 연결된 임시 블롭 스토어(휘발성, TTL)에 보관하고 `blob_id`를 회신한다.
    """

    action: Literal["fetch_image"]
    selector: str
    last: bool = False  # True면 selector에 매칭되는 요소 중 마지막(문서 순서) 것을 대상으로.


class ExtractAction(BaseModel):
    """목록 추출(terminal)."""

    action: Literal["extract"]
    selector: str
    fields: list[str]


class FrameExtractAction(BaseModel):
    """같은 출처 상세 URL을 숨김 iframe으로 로드 후 추출(terminal). 최상위 문서는 이동하지 않는다.

    목록→상세 이동형 사이트에서 `click` 실제 내비게이션이 로더를 언로드해 교정 세션이
    끊기는 문제(specs/22)를 회피한다. `url`은 절대 URL이며, 클라이언트/서버 양쪽에서
    `window.location.origin`(op의 최근 client_meta.url origin)과 일치하는지 검증한다.
    """

    action: Literal["frame_extract"]
    url: str                      # 절대 URL. origin이 다르면 클라·서버 양쪽에서 거부.
    selector: str
    fields: list[str]
    wait_ms: int = 6000            # iframe load 타임아웃(ms)


class FrameTourAction(BaseModel):
    """같은 출처 상세 URL 여러 개를 **전면(전체화면) iframe 하나**로 차례로 이동하며 각각 추출(terminal).

    `frame_extract`(단일·숨김)의 가시적 다중페이지 순회 버전(specs/22 §5). 최상위 문서는 이동하지
    않으므로 로더/교정 세션이 끊기지 않고, 사용자는 전면 iframe에서 각 상세가 넘어가는 것을 본다.
    모든 url은 클라·서버 양쪽에서 op의 현재 origin과 일치하는지 검증한다.
    """

    action: Literal["frame_tour"]
    urls: list[str]                # 순회할 절대 URL들(각각 origin 검증)
    selector: str                  # 각 상세에서 추출할 셀렉터
    fields: list[str]
    dwell_ms: int = 1500           # 각 상세를 보여주는 시간(전면 iframe)
    wait_ms: int = 6000            # 각 iframe load 타임아웃(ms)


class ObserveAction(BaseModel):
    """페이지 구조 요약(읽기 전용) — 제목·주소·반복 요소 묶음·버튼·입력칸 후보와 셀렉터.

    에이전트는 DOM 을 볼 수 없어 셀렉터를 추측해야 했다. 이 결과의 셀렉터를 그대로
    click/extract 에 넣는다. 페이지를 바꾸지 않는다.
    """

    action: Literal["observe"]


# 판별 유니온 — action 필드로 discriminator
Action = Annotated[
    Union[
        ClickAction,
        DragAction,
        ScrollAction,
        HoverAction,
        WaitAction,
        SwipeAction,
        TypeAction,
        ExtractAction,
        ReadClipboardAction,
        FetchImageAction,
        FrameExtractAction,
        FrameTourAction,
        ObserveAction,
    ],
    Field(discriminator="action"),
]


class _ActionParser(BaseModel):
    root: Action = Field(discriminator="action")  # type: ignore[assignment]


def parse_action(data: dict[str, Any]) -> (
    ClickAction | DragAction | ScrollAction | HoverAction | WaitAction
    | SwipeAction | TypeAction | ExtractAction | ReadClipboardAction
    | FetchImageAction | FrameExtractAction | FrameTourAction | ObserveAction
):
    """dict → 검증된 Action 인스턴스. 비-화이트리스트(script 등)는 ValidationError."""
    return _ActionParser(root=data).root  # type: ignore[arg-type,return-value]


# 교정에서 허용되는 액션명(경계 명문화)
ALLOWED_ACTIONS = frozenset({
    "click", "drag", "scroll", "hover", "wait", "swipe", "type", "extract",
    "read_clipboard", "fetch_image", "frame_extract", "frame_tour", "observe",
})


# 레시피(단계 목록) 한 번에 넣을 수 있는 단계 수 — UI 전체 재생·MCP run_recipe 공통.
MAX_STEPS = 20


class StepsError(ValueError):
    """단계 목록 검증 실패(몇 번째 단계인지 포함)."""


def parse_steps(steps: list[dict[str, Any]]) -> list[
    ClickAction | DragAction | ScrollAction | HoverAction | WaitAction
    | SwipeAction | TypeAction | ExtractAction | ReadClipboardAction
    | FetchImageAction | FrameExtractAction | FrameTourAction | ObserveAction
]:
    """단계 목록을 전부 검증해 돌려준다. 하나라도 틀리면 아무것도 돌려주지 않고 StepsError.

    호출부는 이 결과를 받은 뒤에만 큐에 넣는다(부분 발행 금지 — 원자성).
    """
    if not steps:
        raise StepsError("단계가 비어 있음")
    if len(steps) > MAX_STEPS:
        raise StepsError(f"단계 수 상한 초과({len(steps)}>{MAX_STEPS})")
    out = []
    for i, step in enumerate(steps, 1):
        try:
            out.append(parse_action(step))
        except Exception as e:  # ValidationError·형식 오류 모두
            raise StepsError(f"{i}번째 단계가 허용되지 않음: {e}") from None
    return out



_DEFAULT_PORT = {"http": 80, "https": 443}


def _origin(url: str) -> tuple[str, str, int] | None:
    """URL → (scheme, host, port) origin 튜플. 기본 포트 정규화. 파싱 불가면 None."""
    try:
        p = urlparse(url)
        if not p.scheme or not p.hostname:
            return None
        return (p.scheme, p.hostname, p.port or _DEFAULT_PORT.get(p.scheme, 0))
    except ValueError:
        return None


def frame_origin_violation(action: BaseModel, ref_url: str | None) -> str | None:
    """frame_extract/frame_tour 의 대상 URL 이 탭의 최근 주소(ref_url)와 다른 출처면 그 URL, 아니면 None.

    서버측 same-origin 심층 방어(specs/22 §6) — HTTP(/agent/action·/agent/replay)와 MCP(action·run_recipe)가
    같은 판정을 쓴다. ref_url 을 모르면(수집 이력 없음) 통과 — 클라이언트 origin 검증에 맡긴다.
    """
    if not isinstance(action, (FrameExtractAction, FrameTourAction)):
        return None
    ref_origin = _origin(ref_url) if ref_url else None
    if not ref_origin:
        return None
    urls = [action.url] if isinstance(action, FrameExtractAction) else action.urls
    for u in urls:
        uo = _origin(u)
        if uo and uo != ref_origin:
            return u
    return None
