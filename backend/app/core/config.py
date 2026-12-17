"""Central, validated configuration. Loaded once per process."""
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Core
    app_name: str = "LeadFlow Intelligence"
    environment: Literal["development", "test", "production"] = "development"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"
    secret_key: str = Field(..., min_length=32)
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    encryption_key: str | None = None

    # Database
    database_url: str = "postgresql+psycopg2://leadflow:leadflow@127.0.0.1:5432/leadflow"

    # Redis / Celery
    redis_url: str = "redis://127.0.0.1:6379/0"
    celery_broker_url: str | None = None
    celery_result_backend: str | None = None
    celery_task_always_eager: bool = False

    # HTTP
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    log_level: str = "INFO"
    max_upload_bytes: int = 5 * 1024 * 1024
    max_csv_rows: int = 5000
    auth_rate_limit_per_minute: int = 20

    # Enrichment
    enrichment_provider: Literal["mock", "generic"] = "mock"
    enrichment_api_url: str = ""
    enrichment_api_key: str = ""
    enrichment_timeout_seconds: float = 5.0
    enrichment_max_attempts: int = 3
    enrichment_backoff_seconds: float = 1.0
    enrichment_simulate_failure: bool = False
    enrichment_fail_first_attempts: int = 1

    # LLM
    llm_provider: Literal["template", "openai"] = "template"
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 20.0

    # Email delivery
    email_provider: Literal["mock", "gmail"] = "mock"
    email_from_address: str = "outreach@leadflow.local"
    email_from_name: str = "LeadFlow Outreach"
    gmail_access_token: str = ""
    email_allow_real_send: bool = False
    email_timeout_seconds: float = 10.0
    email_max_attempts: int = 3

    # Workflow engine
    workflow_step_max_attempts: int = 3
    workflow_retry_backoff_seconds: float = 2.0
    outbox_poll_seconds: float = 2.0

    @field_validator("secret_key")
    @classmethod
    def secret_key_not_placeholder(cls, v: str) -> str:
        if v.startswith("change-me"):
            raise ValueError("SECRET_KEY still has the example value. Set a real random value.")
        return v

    @property
    def cors_origins_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
