"""cloudflared 터널 URL 파싱 단위테스트 — GT-tunnel (순수, I/O 없음).

실 터널은 live 테스트에서. 여기선 파싱 로직만 가린다(자동화의 깨지기 쉬운 부분).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from tunnel import parse_tunnel_url  # noqa: E402

# 실제 cloudflared 출력 샘플(2026 quick tunnel)
_SAMPLE = (
    "2026-06-05T00:41:36Z INF +-----------------------------------------+\n"
    "2026-06-05T00:41:36Z INF |  Your quick Tunnel has been created!     |\n"
    "2026-06-05T00:41:36Z INF |  https://offer-loose-entrepreneur-scanning.trycloudflare.com  |\n"
    "2026-06-05T00:41:36Z INF +-----------------------------------------+\n"
)


def test_parse_tunnel_url_from_cloudflared_log_GT_tunnel():
    """GT-tunnel: cloudflared 로그에서 공개 trycloudflare URL을 정확히 추출."""
    url = parse_tunnel_url(_SAMPLE)
    assert url == "https://offer-loose-entrepreneur-scanning.trycloudflare.com"


def test_parse_tunnel_url_single_line_GT_tunnel():
    """GT-tunnel: 단일 라인에서도 추출."""
    line = "2026-06-05 INF |  https://abc-def-123.trycloudflare.com  |"
    assert parse_tunnel_url(line) == "https://abc-def-123.trycloudflare.com"


def test_parse_tunnel_url_none_when_absent_GT_tunnel():
    """GT-tunnel: URL이 없으면 None(오탐 방지)."""
    assert parse_tunnel_url("2026 INF Requesting new quick Tunnel...") is None
    assert parse_tunnel_url("https://m.news.nate.com/section") is None
