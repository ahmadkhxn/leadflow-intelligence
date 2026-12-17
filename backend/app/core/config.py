"""Central, validated configuration. Loaded once per process."""
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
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

    # Security
    allowed_hosts: str = ""  # Comma-separated Host headers to accept. Required in production.
    api_rate_limit_per_minute: int = 600  # Per client IP across /api/v1. 0 disables it.
    max_request_bytes: int = 1 * 1024 * 1024  # Bodies above this are rejected (uploads have their own limit).
    trust_proxy_headers: bool = False  # Set true only behind a reverse proxy you control.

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
    email_provider: Literal["mock", "gmail", "smtp", "resend"] = "mock"
    email_from_address: str = "outreach@leadflow.local"
    email_from_name: str = "LeadFlow Outreach"
    gmail_access_token: str = ""
    resend_api_key: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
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

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, v: str) -> str:
        """Accept hosted database URLs such as Render's postgresql://... and add the psycopg2 driver."""
        if v.startswith("postgres://"):
            v = "postgresql://" + v[len("postgres://"):]
        if v.startswith("postgresql://"):
            v = "postgresql+psycopg2://" + v[len("postgresql://"):]
        return v

    @model_validator(mode="after")
    def production_hardening(self):
        """Refuse to start in production with unsafe defaults."""
        if self.environment != "production":
            return self
        problems: list[str] = []
        origins = self.cors_origins_list
        if not origins:
            problems.append("CORS_ORIGINS must list your frontend origin(s)")
        elif any(o == "*" or not o.startswith("https://") for o in origins):
            problems.append("CORS_ORIGINS must use https:// and must not contain *")
        hosts = self.allowed_hosts_list
        if not hosts:
            problems.append("ALLOWED_HOSTS must list your API host name(s)")
        elif "*" in hosts:
            problems.append("ALLOWED_HOSTS must not contain *")
        if self.debug:
            problems.append("DEBUG must be false")
        if len(set(self.secret_key)) < 10:
            problems.append("SECRET_KEY must be a strong random value")
        if "leadflow:leadflow@" in self.database_url:
            problems.append("DATABASE_URL must use a real password, not the default")
        if problems:
            raise ValueError("Unsafe production configuration: " + "; ".join(problems))
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def allowed_hosts_list(self) -> list[str]:
        return [item.strip() for item in self.allowed_hosts.split(",") if item.strip()]

    @property
    def broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
