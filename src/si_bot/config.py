"""Application configuration loaded from environment variables and .env."""

from __future__ import annotations

from datetime import UTC, timedelta, timezone, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for si-bot."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    qq_app_id: str = Field(default="", alias="QQ_APP_ID")
    qq_client_secret: str = Field(default="", alias="QQ_CLIENT_SECRET")
    qq_sandbox: bool = Field(default=False, alias="QQ_SANDBOX")
    qq_auth_url: str = Field(
        default="https://bots.qq.com/app/getAppAccessToken",
        alias="QQ_AUTH_URL",
    )

    bot_admin_openids: str = Field(default="", alias="BOT_ADMIN_OPENIDS")
    db_path: Path = Field(default=Path("data/si_bot.db"), alias="DB_PATH")
    recipes_path: Path = Field(default=Path("data/recipes.json"), alias="RECIPES_PATH")
    cache_dir: Path = Field(default=Path("data/cache"), alias="CACHE_DIR")
    endfield_data_api_base: str = Field(
        default="https://api.github.com/repos/rmxlinux/EndfieldData/contents/TableCfg",
        alias="ENDFIELD_DATA_API_BASE",
    )
    efsim_api_base: str = Field(
        default="https://api.github.com/repos/HetmesAskalana/efsim/contents/public",
        alias="EFSIM_API_BASE",
    )
    announcement_api_url: str = Field(
        default="https://web-api.hypergryph.com/content/v1/announcements?app=endfield",
        alias="ANNOUNCEMENT_API_URL",
    )
    tz: str = Field(default="Asia/Shanghai", alias="TZ")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    command_prefixes: str = Field(default="/,!", alias="COMMAND_PREFIXES")

    signin_cron_hour: int = Field(default=8, ge=0, le=23, alias="SIGNIN_CRON_HOUR")
    signin_cron_minute: int = Field(default=15, ge=0, le=59, alias="SIGNIN_CRON_MINUTE")

    llm_base_url: str = Field(default="https://api.openai.com/v1", alias="LLM_BASE_URL")
    llm_api_key: str = Field(default="", alias="LLM_API_KEY")
    llm_model: str = Field(default="gpt-4o-mini", alias="LLM_MODEL")
    endfield_mcp_url: str = Field(default="", alias="ENDFIELD_MCP_URL")
    ocr_api_url: str = Field(default="", alias="OCR_API_URL")

    @property
    def qq_api_base(self) -> str:
        """Return QQ Bot REST API base URL depending on sandbox mode."""
        if self.qq_sandbox:
            return "https://sandbox.api.sgroup.qq.com"
        return "https://api.sgroup.qq.com"

    @property
    def prefix_list(self) -> tuple[str, ...]:
        """Return non-empty command prefixes."""
        items = [p.strip() for p in self.command_prefixes.split(",") if p.strip()]
        return tuple(items) if items else ("/",)

    @property
    def admin_openid_set(self) -> set[str]:
        """Return configured global bot admin openids."""
        return {x.strip() for x in self.bot_admin_openids.split(",") if x.strip()}


def resolve_tz(tz_name: str) -> tzinfo:
    """Resolve an IANA timezone with safe fallback on systems without zoneinfo."""
    try:
        return ZoneInfo(tz_name)
    except Exception:
        if tz_name == "Asia/Shanghai":
            return timezone(timedelta(hours=8))
        return UTC
