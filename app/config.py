from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+asyncpg://samba:samba@localhost:5440/samba"

    # Auth
    jwt_secret: SecretStr
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 60 * 24 * 7

    # LLM
    anthropic_api_key: SecretStr | None = None  # falls back to the SDK's own credential resolution
    # Model and effort per call type. Chosen for cost: a scored hand (four racks plus the
    # board) has to stay well under ~$0.50. See README "LLM cost".
    hand_llm_model: str = "claude-sonnet-5-5"
    hand_llm_effort: Effort = "medium"
    board_llm_model: str = "claude-sonnet-5-5"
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

    # Uploads
    max_upload_bytes: int = 20 * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
