import json
from typing import Any, ClassVar
from pydantic import field_validator, AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """System settings for Arachne Control Server.

    Loads from environment variables or .env file.
    """
    model_config: ClassVar[SettingsConfigDict] = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True
    )

    # CORS origins to allow
    ALLOW_ORIGINS: str | list[str] = ["*"]

    # Database connection URL
    DB_URL: str = "sqlite:///arachne.db"

    DISABLE_AUTH: bool = Field(default=False, validation_alias=AliasChoices("ARACHNE_DISABLE_AUTH", "DISABLE_AUTH"))

    # 관리 API/WebUI 보호 토큰. 빈 값이면 무인증(로컬 기본). 설정 시 관리 엔드포인트는
    # X-Admin-Token 헤더 또는 ?token= 쿼리로 일치해야 한다. (수집 런타임 API는 항상 개방)
    ADMIN_TOKEN: str = ""

    # Target whitelist or parsing definitions
    TARGETS: str | dict[str, Any] = "{}"

    # 공개 URL 터널 설정 (specs/21_tunnel.md)
    PUBLIC_URL: str = Field(default="", validation_alias=AliasChoices("ARACHNE_PUBLIC_URL", "PUBLIC_URL"))
    # 임시 공개 HTTPS(cloudflared quick tunnel) 명시 opt-in. 기본 OFF(로컬 전용).
    # 목적=임시 HTTPS 구성·테스트. 정상 서비스는 고정 인증서+인바운드(PUBLIC_URL/리버스프록시).
    ENABLE_TUNNEL: bool = Field(default=False, validation_alias=AliasChoices("ARACHNE_ENABLE_TUNNEL", "ENABLE_TUNNEL"))
    # kill-switch: 설정 시 ENABLE_TUNNEL보다 우선해 터널 완전 억제.
    DISABLE_TUNNEL: bool = Field(default=False, validation_alias=AliasChoices("ARACHNE_DISABLE_TUNNEL", "DISABLE_TUNNEL"))
    ARACHNE_PORT: int = Field(default=8000, validation_alias=AliasChoices("ARACHNE_PORT"))
    TUNNEL_WAIT_SECS: int = Field(default=15, validation_alias=AliasChoices("ARACHNE_TUNNEL_WAIT_SECS", "TUNNEL_WAIT_SECS"))

    @field_validator("DISABLE_AUTH", "DISABLE_TUNNEL", "ENABLE_TUNNEL", mode="before")
    @classmethod
    def parse_bool_flag(cls, v: Any) -> bool:
        """빈 문자열/None/공백을 False로 정규화.

        `.env`에 `ARACHNE_DISABLE_AUTH=`처럼 값 없이 적는 흔한 실수가 pydantic bool
        파싱 실패 → 기동 크래시로 번지지 않도록 한다(빈 값 = 비활성 안 함 = 안전 기본).
        """
        if v is None:
            return False
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            s = v.strip().lower()
            if s == "":
                return False
            return s in ("1", "true", "yes", "on", "y", "t")
        return bool(v)

    @field_validator("ALLOW_ORIGINS", mode="before")
    @classmethod
    def parse_allow_origins(cls, v: Any) -> str | list[str]:
        """Parses ALLOW_ORIGINS if it's a JSON string or comma-separated string."""
        if isinstance(v, str):
            val = v.strip()
            if not val:
                return ["*"]
            if val.startswith("[") and val.endswith("]"):
                try:
                    parsed = json.loads(val)
                    if isinstance(parsed, list):
                        return [str(item) for item in parsed]
                except json.JSONDecodeError:
                    pass
            if "," in val:
                return [item.strip() for item in val.split(",") if item.strip()]
            return [val]
        if isinstance(v, list):
            return [str(item) for item in v]
        return ["*"]

    @field_validator("PUBLIC_URL", mode="before")
    @classmethod
    def validate_public_url(cls, v: Any) -> str:
        if not isinstance(v, str):
            return ""
        val = v.strip()
        if val and not (val.startswith("http://") or val.startswith("https://")):
            raise ValueError(f"PUBLIC_URL은 http:// 또는 https://로 시작해야 합니다: {val!r}")
        return val

    @field_validator("TUNNEL_WAIT_SECS", mode="before")
    @classmethod
    def validate_tunnel_wait(cls, v: Any) -> int:
        import logging as _logging
        try:
            n = int(v)
        except (TypeError, ValueError):
            return 15
        if not (5 <= n <= 60):
            _logging.getLogger("arachne.config").warning(
                "TUNNEL_WAIT_SECS=%d 범위 초과(5~60) — 기본값 15로 폴백", n
            )
            return 15
        return n

    @field_validator("TARGETS", mode="before")
    @classmethod
    def parse_targets(cls, v: Any) -> str | dict[str, Any]:
        """Parses TARGETS JSON string if provided."""
        if isinstance(v, str):
            val = v.strip()
            if not val:
                return {}
            if val.startswith("{") and val.endswith("}"):
                try:
                    parsed = json.loads(val)
                    if isinstance(parsed, dict):
                        return {str(k): val for k, val in parsed.items()}
                except json.JSONDecodeError:
                    pass
        if isinstance(v, dict):
            return {str(k): val for k, val in v.items()}
        return {}


# Global settings instance
settings = Settings()
