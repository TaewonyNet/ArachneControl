# pyright: reportCallInDefaultInitializer=false
from pathlib import Path
from fastapi import APIRouter, Depends, Request
from arachne.api.deps import get_telemetry, TelemetryTracker

router = APIRouter()

def _read_version() -> str:
    """루트 VERSION 파일을 읽어 버전 문자열을 반환한다. 파일이 없으면 'unknown'."""
    version_file = Path(__file__).resolve().parent.parent.parent.parent.parent / "VERSION"
    try:
        return version_file.read_text(encoding="utf-8").strip()
    except OSError:
        return "unknown"

@router.get("/status")
async def get_status(
    request: Request,
    telemetry: TelemetryTracker = Depends(get_telemetry),
) -> dict[str, object]:
    metrics = telemetry.get_all()
    base_url: str | None = getattr(request.app.state, "base_url", None)
    tunnel_mode: str = getattr(request.app.state, "tunnel_mode", "pending")
    return {
        "published": metrics.get("published", 0),
        "received": metrics.get("received", 0),
        "stored": metrics.get("stored", 0),
        "errors": metrics.get("errors", 0),
        "queue_dropped": metrics.get("queue_dropped", 0),
        "rate_limited": metrics.get("rate_limited", 0),
        "version": _read_version(),
        "base_url": base_url,
        "tunnel_mode": tunnel_mode,
    }
