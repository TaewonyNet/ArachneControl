# pyright: reportCallInDefaultInitializer=false
from arachne import __version__
from fastapi import APIRouter, Depends, Request
from arachne.api.deps import get_telemetry, TelemetryTracker
from arachne.config import settings

router = APIRouter()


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
        "version": __version__,
        "base_url": base_url,
        "tunnel_mode": tunnel_mode,
        "ui_enabled": settings.ENABLE_UI,
    }
