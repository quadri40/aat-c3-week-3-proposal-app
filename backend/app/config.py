from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/proposals"

    session_hours: int = 12
    cookie_secure: bool = True
    # Header set by the trusted proxy in front of us. Empty means use the socket address.
    client_ip_header: str = ""

    login_max_failures_per_account: int = 5
    login_max_failures_per_ip: int = 20
    login_window_minutes: int = 15

    anthropic_api_key: SecretStr | None = None
    # Replaces every provider with canned output. Never allowed in production.
    simulate_llm: bool = False
    llm_timeout_seconds: float = 60
    llm_max_output_tokens: int = 8000

    ai_daily_cap_usd: Decimal = Decimal("3")
    ai_total_cap_usd: Decimal = Decimal("15")

    job_lease_seconds: int = 300
    job_max_attempts: int = 2
    worker_poll_seconds: float = 1

    demo_password: SecretStr | None = None

    @model_validator(mode="after")
    def production_is_strict(self) -> "Settings":
        if self.environment == "production":
            if self.simulate_llm:
                raise ValueError("SIMULATE_LLM is not allowed in production")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
