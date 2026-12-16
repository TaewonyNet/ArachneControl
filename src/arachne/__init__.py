"""Arachne — browser-session based dynamic control data collection system."""
from importlib import metadata as _metadata
from pathlib import Path as _Path


def _detect_version() -> str:
    """버전 단일 진실원은 루트 `VERSION`(소스 체크아웃). 설치본(wheel·`uv tool install`)엔
    그 파일이 없으므로 패키지 메타데이터로 폴백한다. 둘 다 없으면 'unknown'."""
    version_file = _Path(__file__).resolve().parents[2] / "VERSION"
    try:
        return version_file.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    try:
        return _metadata.version("arachne")
    except _metadata.PackageNotFoundError:
        return "unknown"


__version__ = _detect_version()
