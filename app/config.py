from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://samba:samba@localhost:5440/samba"
    # Comma-separated origins allowed to call the API from a browser, e.g. the Vercel site.
    cors_origins: str = ""

    @field_validator("database_url")
    @classmethod
    def _asyncpg_url(cls, v: str) -> str:
        # Hosts like Railway hand out postgres:// or postgresql:// URLs; we need the asyncpg driver.
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+asyncpg://" + v.removeprefix(prefix)
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    # Auth
    jwt_secret: SecretStr
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 60 * 24 * 7

    # LLM
    anthropic_api_key: SecretStr | None = None  # falls back to the SDK's own credential resolution
    # Model and effort per call type, chosen for cost: a scored round (four racks plus the
    # board) has to stay well under ~$0.50. Measured on real photos (see README "LLM cost"):
    # Haiku reads racks correctly for ~0.1c; only Opus read the board correctly (~9.5c).
    hand_llm_model: str = "claude-haiku-5-5"
    hand_llm_effort: Effort = "medium"
    board_llm_model: str = "claude-opus-5-5"
    board_llm_effort: Effort = "medium"
    llm_max_tokens: int = 16000
    llm_timeout_seconds: float = 300.0  # multi-photo board reads at high effort can be slow

    # Credits
    signup_bonus_credits: int = 0
    hand_scan_credit_cost: int = 0  # charged once per hand scan, however many photos it takes
    board_scan_credit_cost: int = 0  # charged once per scan, however many photos it takes

    # Photos per scan
    hand_scan_max_photos: int = 3
    board_scan_max_photos: int = 4
    # Re-reads with a player's note, per scan (each is a full model call)
    scan_feedback_max: int = 5

    # Uploads
    max_upload_bytes: int = 20 * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
