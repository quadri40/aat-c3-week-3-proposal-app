import base64
import binascii
from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import EmailStr, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def signing_key(secret: SecretStr) -> bytes:
    """The key inside a webhook secret, as the Standard Webhooks format writes it."""
    return base64.b64decode(secret.get_secret_value().removeprefix("whsec_"), validate=True)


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
    # Used only when Anthropic can't answer.
    openai_api_key: SecretStr | None = None
    # Replaces every provider with canned output. Never allowed in production.
    simulate_llm: bool = False
    llm_timeout_seconds: float = 60
    llm_max_output_tokens: int = 8000

    # After this many failures in a row we stop asking a provider for a while, if there is another.
    llm_breaker_failures: int = 3
    llm_breaker_minutes: int = 2

    ai_daily_cap_usd: Decimal = Decimal("5")
    ai_total_cap_usd: Decimal = Decimal("15")

    # Supporting files. "simulated" matches on shared words and is for development.
    embeddings_mode: Literal["simulated", "disabled", "voyage"] = "disabled"
    voyage_api_key: SecretStr | None = None
    embedding_model: str = "voyage-4"
    embedding_timeout_seconds: float = 30
    max_file_bytes: int = 10 * 1024 * 1024
    max_files_per_proposal: int = 5
    max_library_files: int = 50

    job_lease_seconds: int = 300
    job_max_attempts: int = 2
    worker_poll_seconds: float = 1

    # Where people open the app; used in links inside emails.
    public_url: str = "http://localhost:3000"
    # "simulated" sends nothing and is for development; "disabled" refuses to send.
    email_mode: Literal["simulated", "disabled", "resend"] = "disabled"
    resend_api_key: SecretStr | None = None
    resend_webhook_secret: SecretStr | None = None
    email_from: str = "Koya Talent <proposals@example.invalid>"
    # Where clients write to us: replies, and the address in the proposal. Never someone's account email.
    email_contact: EmailStr | None = None
    # Comma-separated. Nobody else can be emailed, whatever a proposal says.
    email_allowlist: str = ""
    email_timeout_seconds: float = 20
    # Resend forgets idempotency keys after 24 hours, so stop retrying before then.
    delivery_retry_hours: float = 23

    # Shared with the call notetaker, in the same form as Resend's: "whsec_" and then base64.
    notes_webhook_secret: SecretStr | None = None

    link_secret: SecretStr = SecretStr("development-only-link-secret-not-for-production")
    link_days: int = 30
    link_access_days: int = 90
    link_downloads_per_window: int = 10
    link_download_window_minutes: int = 10

    pdf_timeout_seconds: float = 30

    demo_password: SecretStr | None = None

    @field_validator("notes_webhook_secret", "openai_api_key", "email_contact", mode="before")
    @classmethod
    def blank_is_unset(cls, value: object) -> object:
        return value or None

    @model_validator(mode="after")
    def production_is_strict(self) -> "Settings":
        if self.environment == "production":
            if self.simulate_llm:
                raise ValueError("SIMULATE_LLM is not allowed in production")
            if self.embeddings_mode == "simulated":
                raise ValueError("EMBEDDINGS_MODE=simulated is not allowed in production")
            if not self.cookie_secure:
                raise ValueError("COOKIE_SECURE must be true in production")
            if self.email_mode == "simulated":
                raise ValueError("EMAIL_MODE=simulated is not allowed in production")
            secret = self.link_secret.get_secret_value()
            if len(secret) < 32 or secret.startswith("development-only"):
                raise ValueError("LINK_SECRET must be set to at least 32 random characters in production")
        if self.notes_webhook_secret:
            try:
                strong = len(signing_key(self.notes_webhook_secret)) >= 24
            except binascii.Error:
                strong = False
            if not strong:
                raise ValueError(
                    "NOTES_WEBHOOK_SECRET must be whsec_ and then 24 or more random bytes in base64"
                )
        if self.embeddings_mode == "voyage" and not self.voyage_api_key:
            raise ValueError("EMBEDDINGS_MODE=voyage needs VOYAGE_API_KEY")
        if self.email_mode == "resend" and not (self.resend_api_key and self.resend_webhook_secret):
            raise ValueError("EMAIL_MODE=resend needs RESEND_API_KEY and RESEND_WEBHOOK_SECRET")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
