"""Test configuration. Uses a separate database (leadflow_test) and Redis DB 15.

Environment is set before the app is imported so settings pick it up.
"""
import csv
import io
import os
import uuid

os.environ["DATABASE_URL"] = "postgresql+psycopg2://leadflow:leadflow@127.0.0.1:5432/leadflow_test"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6379/15"
os.environ["CELERY_BROKER_URL"] = "redis://127.0.0.1:6379/15"
os.environ["CELERY_RESULT_BACKEND"] = "redis://127.0.0.1:6379/15"
os.environ["CELERY_TASK_ALWAYS_EAGER"] = "true"
os.environ["ENVIRONMENT"] = "test"
os.environ["SECRET_KEY"] = "test-secret-key-for-leadflow-tests-0000000000"
os.environ["ENCRYPTION_KEY"] = ""
os.environ["AUTH_RATE_LIMIT_PER_MINUTE"] = "1000"
os.environ["WORKFLOW_RETRY_BACKOFF_SECONDS"] = "0"
os.environ["ENRICHMENT_BACKOFF_SECONDS"] = "0"
os.environ["ENRICHMENT_SIMULATE_FAILURE"] = "false"
os.environ["ENRICHMENT_MAX_ATTEMPTS"] = "3"
os.environ["ENRICHMENT_PROVIDER"] = "mock"
os.environ["LLM_PROVIDER"] = "template"
os.environ["EMAIL_PROVIDER"] = "mock"
os.environ["LOG_LEVEL"] = "WARNING"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.redis_client import get_redis
from app.db.session import engine
from app.main import app
from app.models import Base

TABLES = ", ".join(f'"{t}"' for t in Base.metadata.tables.keys())


@pytest.fixture(autouse=True)
def clean_state():
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE TABLE {TABLES} RESTART IDENTITY CASCADE"))
    try:
        get_redis().flushdb()
    except Exception:
        pass
    settings = get_settings()
    settings.enrichment_simulate_failure = False
    settings.enrichment_fail_first_attempts = 1
    settings.enrichment_provider = "mock"
    settings.enrichment_max_attempts = 3
    settings.enrichment_api_url = ""
    settings.email_provider = "mock"
    settings.email_allow_real_send = False
    settings.smtp_host = ""
    settings.smtp_port = 587
    settings.smtp_username = ""
    settings.smtp_password = ""
    settings.smtp_use_tls = True
    settings.smtp_use_ssl = False
    settings.gmail_access_token = ""
    settings.resend_api_key = ""
    settings.email_max_attempts = 3
    settings.celery_task_always_eager = True
    settings.auth_rate_limit_per_minute = 1000
    settings.api_rate_limit_per_minute = 600
    settings.max_request_bytes = 1024 * 1024
    settings.trust_proxy_headers = False
    settings.workflow_retry_backoff_seconds = 0
    settings.llm_provider = "template"
    settings.llm_api_key = ""
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"


def register(client: TestClient, email: str | None = None, password: str = "StrongPass123!") -> dict:
    email = email or unique_email()
    response = client.post("/api/v1/auth/register", json={
        "email": email,
        "password": password,
        "full_name": "Test User",
        "sender_name": "Test Sender",
        "sender_title": "Founder",
        "sender_company": "TestCo",
    })
    assert response.status_code == 201, response.text
    data = response.json()
    return {
        "email": email,
        "password": password,
        "token": data["tokens"]["access_token"],
        "refresh_token": data["tokens"]["refresh_token"],
        "user": data["user"],
        "headers": {"Authorization": f"Bearer {data['tokens']['access_token']}"},
    }


def make_csv(rows: list[dict], columns: list[str] | None = None) -> bytes:
    if columns is None:
        columns = []
        for row in rows:
            for key in row.keys():
                if key not in columns:
                    columns.append(key)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c, "") for c in columns})
    return buffer.getvalue().encode("utf-8")


def small_rows(prefix: str = "acme") -> list[dict]:
    return [
        {
            "company_name": f"{prefix.title()} Analytics",
            "company_website": f"https://www.{prefix}analytics.io",
            "industry": "SaaS",
            "company_size": "51-200",
            "country": "United States",
            "contact_name": "Dana Founder",
            "contact_email": f"dana@{prefix}analytics.io",
            "job_title": "Founder",
            "linkedin_url": f"https://linkedin.com/in/dana-{prefix}",
            "source": "conference",
        },
        {
            "company_name": f"{prefix.title()} Health",
            "company_website": f"{prefix}health.com",
            "industry": "Healthcare",
            "company_size": "201-500",
            "country": "Germany",
            "contact_name": "Max Director",
            "contact_email": f"max@{prefix}health.com",
            "job_title": "Marketing Director",
            "linkedin_url": "",
            "source": "webinar",
        },
    ]


def upload_csv(client: TestClient, headers: dict, rows: list[dict], filename: str = "leads.csv", **data):
    files = {"file": (filename, make_csv(rows), "text/csv")}
    return client.post("/api/v1/imports", headers=headers, files=files, data=data)
