import json
from typing import Any, ClassVar
from pydantic import field_validator, AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from arachne.domain.mcp_policy import DEFAULT_HOSTS as DEFAULT_MCP_HOSTS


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

    # Rate-limit (specs/08 §7, P1 로드맵 해소). 분당 요청 상한 — op_id(있으면)·client IP별
    # 독립 카운터(터널 뒤에서는 IP가 전부 동일해질 수 있어 op 키를 우선한다).
    # 0 이하면 비활성(로컬 개발 편의). 기본은 폴링 트래픽(fast 2s)을 고려한 넉넉한 상한.
    RATE_LIMIT_ENABLED: bool = Field(default=True, validation_alias=AliasChoices("ARACHNE_RATE_LIMIT_ENABLED", "RATE_LIMIT_ENABLED"))
    RATE_LIMIT_PER_MINUTE: int = Field(default=600, validation_alias=AliasChoices("ARACHNE_RATE_LIMIT_PER_MINUTE", "RATE_LIMIT_PER_MINUTE"))

    # 데이터 보존정책(specs/08 §3, PII). 0(기본)=무제한 보존(현 동작 유지, 안전 기본).
    # N>0이면 received_at 기준 N일 지난 수집 데이터를 기동 시 1회 + 매일 자동 정리.
    RETENTION_DAYS: int = Field(default=0, validation_alias=AliasChoices("ARACHNE_RETENTION_DAYS", "RETENTION_DAYS"))

    # MCP 서버 노출(specs/18 Phase6). 기본 OFF — 명시 opt-in(에이전트 제어 표면은
    # host allowlist가 기본 거부라도 노출 자체를 최소화하는 게 secure-by-default).
    # arachne[mcp] extra(mcp SDK) 미설치 시 True여도 경고 로깅 후 자동 skip(기동 크래시 금지).
    ENABLE_MCP: bool = Field(default=False, validation_alias=AliasChoices("ARACHNE_ENABLE_MCP", "ENABLE_MCP"))
    # MCP 로 제어할 수 있는 사이트 호스트(쉼표 구분). 기본은 내 컴퓨터 주소만 — 공개 사이트는 여기에
    # 적어야 에이전트가 제어한다(예: `localhost,127.0.0.1,::1,shop.example.com`). 빈 값이면 전부 거부.
    MCP_HOST_ALLOWLIST: str = Field(
        default=DEFAULT_MCP_HOSTS,
        validation_alias=AliasChoices("ARACHNE_MCP_HOST_ALLOWLIST", "MCP_HOST_ALLOWLIST"),
    )
    # 관리 WebUI(/ui). 끄면 서버는 API·MCP 만(헤드리스 — 에이전트·스크립트로만 쓸 때). 기능은 그대로다.
    ENABLE_UI: bool = Field(default=True, validation_alias=AliasChoices("ARACHNE_ENABLE_UI", "ENABLE_UI"))

    @field_validator("DISABLE_AUTH", "DISABLE_TUNNEL", "ENABLE_TUNNEL", "RATE_LIMIT_ENABLED", "ENABLE_MCP", "ENABLE_UI", mode="before")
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

    @field_validator("RETENTION_DAYS", mode="before")
    @classmethod
    def validate_retention_days(cls, v: Any) -> int:
        """음수/파싱불가 값은 0(무제한 보존, 안전 기본)으로 폴백 — 잘못된 값으로 전체
        데이터가 실수로 삭제되는 사고를 방지한다."""
        try:
            n = int(v)
        except (TypeError, ValueError):
            return 0
        return n if n > 0 else 0

    @field_validator("TARGETS", mode="before")
    @classmethod
    def parse_targets(cls, v: Any) -> str | dict[str, Any]:
        """TARGETS JSON 객체 문자열(`{"호스트": ...}`)을 dict 로. 비어 있으면 {}.

        해석할 수 없는 값은 {}(대상 없음)로 두되 경고를 남긴다 — 조용히 비면 "왜 수집이 안 되지"를
        찾기 어렵다(specs/05).
        """
        import logging as _logging
        if isinstance(v, dict):
            return {str(k): val for k, val in v.items()}
        if v is None:
            return {}
        if isinstance(v, str):
            val = v.strip()
            if not val:
                return {}
            try:
                parsed = json.loads(val)
            except json.JSONDecodeError as e:
                _logging.getLogger("arachne.config").warning(
                    "TARGETS 를 JSON 으로 읽지 못해 무시함(대상 없음으로 기동): %s", e.msg
                )
                return {}
            if isinstance(parsed, dict):
                return {str(k): item for k, item in parsed.items()}
        _logging.getLogger("arachne.config").warning(
            "TARGETS 는 JSON 객체여야 함(예: {\"shop.example.com\": {}}) — 무시함(대상 없음으로 기동)"
        )
        return {}


# Global settings instance
settings = Settings()
