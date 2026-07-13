# -*- coding: utf-8 -*-
"""Prometheus 메트릭 export (specs/06 §관측성 export 로드맵, P2 해소).

`/status`(JSON)와 같은 소스(`TelemetryTracker`)를 Prometheus 텍스트 노출 형식(exposition
format)으로 재노출한다. 새 무거운 의존성(prometheus_client) 없이 표준 텍스트 포맷을
직접 구성 — 인메모리 카운터 6개뿐이라 그 정도로 충분하다(과설계 금지).
"""
from pathlib import Path
from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from arachne.api.deps import get_telemetry, TelemetryTracker

router = APIRouter()

# Prometheus 텍스트 노출 형식 콘텐츠 타입(exposition format v0.0.4).
_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

_COUNTER_HELP: dict[str, str] = {
    "published": "command가 payload를 발행한 횟수",
    "received": "collect 수신(write-ahead) 횟수",
    "stored": "worker가 stored로 적재한 횟수(기동 복구 포함)",
    "errors": "저장/큐/워커 예외 발생 횟수",
    "queue_dropped": "큐 포화로 publish가 드롭된 횟수(write-ahead로 무손실 유지)",
    "rate_limited": "rate-limit(429)으로 거부된 요청 수",
}


def _read_version() -> str:
    version_file = Path(__file__).resolve().parent.parent.parent.parent.parent / "VERSION"
    try:
        return version_file.read_text(encoding="utf-8").strip()
    except OSError:
        return "unknown"


@router.get("/metrics", response_class=PlainTextResponse)
async def get_metrics(telemetry: TelemetryTracker = Depends(get_telemetry)) -> PlainTextResponse:
    metrics = telemetry.get_all()
    lines: list[str] = []
    for name, help_text in _COUNTER_HELP.items():
        metric = f"arachne_{name}_total"
        lines.append(f"# HELP {metric} {help_text}")
        lines.append(f"# TYPE {metric} counter")
        lines.append(f"{metric} {metrics.get(name, 0)}")
    lines.append("# HELP arachne_build_info 빌드 정보(항상 1, version 라벨로 구분)")
    lines.append("# TYPE arachne_build_info gauge")
    lines.append(f'arachne_build_info{{version="{_read_version()}"}} 1')
    body = "\n".join(lines) + "\n"
    return PlainTextResponse(content=body, media_type=_CONTENT_TYPE)
