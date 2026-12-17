"""Resend email provider tests. The HTTP calls are faked; no external network is used."""
import httpx
import pytest

from app.core.config import get_settings
from app.core.errors import PermanentProviderError, TransientProviderError
from app.services import email_delivery
from app.services.email_delivery import AmbiguousDeliveryError, ResendEmailProvider
from tests.conftest import register, small_rows, upload_csv


class FakeResponse:
    def __init__(self, status_code: int, payload=None) -> None:
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


def configure_resend(*, allow: bool = True, key: str = "re_test_key") -> None:
    settings = get_settings()
    settings.email_provider = "resend"
    settings.email_allow_real_send = allow
    settings.resend_api_key = key
    settings.email_from_address = "outreach@example.test"
    settings.email_from_name = "LeadFlow Outreach"


def test_resend_send_is_blocked_without_explicit_flag(monkeypatch):
    configure_resend(allow=False)
    calls = []
    monkeypatch.setattr(email_delivery.httpx, "post", lambda *a, **k: calls.append(1))
    with pytest.raises(PermanentProviderError) as exc:
        ResendEmailProvider().send("dana@acme.test", "Subject", "Body")
    assert "EMAIL_ALLOW_REAL_SEND" in str(exc.value)
    assert calls == []


def test_resend_send_is_blocked_without_api_key(monkeypatch):
    configure_resend(key="")
    calls = []
    monkeypatch.setattr(email_delivery.httpx, "post", lambda *a, **k: calls.append(1))
    with pytest.raises(PermanentProviderError) as exc:
        ResendEmailProvider().send("dana@acme.test", "Subject", "Body")
    assert "RESEND_API_KEY" in str(exc.value)
    assert calls == []


def test_resend_sends_message_and_returns_id(monkeypatch):
    configure_resend()
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured.update({"url": url, "headers": headers, "json": json, "timeout": timeout})
        return FakeResponse(200, {"id": "email_123"})

    monkeypatch.setattr(email_delivery.httpx, "post", fake_post)
    message_id = ResendEmailProvider().send("dana@acme.test", "Hello from LeadFlow", "Plain body text.")
    assert message_id == "email_123"
    assert captured["url"] == "https://api.resend.com/emails"
    assert captured["headers"]["Authorization"] == "Bearer re_test_key"
    assert captured["json"] == {
        "from": "LeadFlow Outreach <outreach@example.test>",
        "to": ["dana@acme.test"],
        "subject": "Hello from LeadFlow",
        "text": "Plain body text.",
    }


def test_resend_permanent_error_is_not_retried(monkeypatch):
    configure_resend()
    monkeypatch.setattr(email_delivery.httpx, "post", lambda *a, **k: FakeResponse(422, {"message": "invalid from"}))
    with pytest.raises(PermanentProviderError) as exc:
        ResendEmailProvider().send("dana@acme.test", "Subject", "Body")
    assert "HTTP 422" in str(exc.value)


def test_resend_transient_error_raises_retryable(monkeypatch):
    configure_resend()
    monkeypatch.setattr(email_delivery.httpx, "post", lambda *a, **k: FakeResponse(503, {}))
    with pytest.raises(TransientProviderError) as exc:
        ResendEmailProvider().send("dana@acme.test", "Subject", "Body")
    assert "HTTP 503" in str(exc.value)


def test_resend_timeout_is_ambiguous(monkeypatch):
    configure_resend()

    def fake_post(*a, **k):
        raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(email_delivery.httpx, "post", fake_post)
    with pytest.raises(AmbiguousDeliveryError):
        ResendEmailProvider().send("dana@acme.test", "Subject", "Body")


def test_approved_draft_is_sent_through_outbox_via_resend(client, monkeypatch):
    configure_resend()
    sent = []

    def fake_post(url, headers=None, json=None, timeout=None):
        sent.append({"url": url, "headers": headers, "json": json})
        return FakeResponse(200, {"id": "re_msg_1"})

    monkeypatch.setattr(email_delivery.httpx, "post", fake_post)
    auth = register(client)
    headers = auth["headers"]
    assert upload_csv(client, headers, small_rows("resendflow")[:1]).status_code == 202
    draft = client.get("/api/v1/drafts", headers=headers).json()["items"][0]
    approved = client.post(f"/api/v1/drafts/{draft['id']}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    detail = client.get(f"/api/v1/drafts/{draft['id']}", headers=headers).json()
    assert detail["status"] == "sent"
    delivery = detail["deliveries"][0]
    assert delivery["status"] == "sent"
    assert delivery["provider"] == "resend"
    assert delivery["provider_message_id"] == "re_msg_1"
    assert len(sent) == 1
    assert sent[0]["headers"]["Authorization"] == "Bearer re_test_key"
    assert sent[0]["json"]["to"] == [draft["lead_email"]]


def test_resend_integration_status_and_connection_check(client, monkeypatch):
    configure_resend()

    def fake_get(url, headers=None, timeout=None):
        assert url == "https://api.resend.com/domains"
        assert headers["Authorization"] == "Bearer re_test_key"
        return FakeResponse(200, {"data": [{"name": "example.test", "status": "verified"}]})

    monkeypatch.setattr(email_delivery.httpx, "get", fake_get)
    auth = register(client)
    headers = auth["headers"]
    email = {s["category"]: s for s in client.get("/api/v1/integrations", headers=headers).json()}["email"]
    assert email["provider"] == "resend"
    assert email["mode"] == "real"
    assert email["configured"] is True

    tested = client.post("/api/v1/integrations/email/test", headers=headers)
    assert tested.status_code == 200, tested.text
    body = tested.json()
    assert body["status"] == "connected"
    assert body["note"].startswith("Connected to Resend.")
    assert "No email was sent." in body["note"]
    assert "re_test_key" not in body["note"]


def test_resend_connection_check_reports_bad_key(client, monkeypatch):
    configure_resend()
    monkeypatch.setattr(email_delivery.httpx, "get", lambda *a, **k: FakeResponse(401, {}))
    auth = register(client)
    headers = auth["headers"]
    body = client.post("/api/v1/integrations/email/test", headers=headers).json()
    assert body["status"] == "error"
    assert body["note"].startswith("Resend check failed:")


def test_integration_reports_missing_resend_settings(client):
    settings = get_settings()
    settings.email_provider = "resend"
    settings.email_allow_real_send = False
    settings.resend_api_key = ""
    auth = register(client)
    headers = auth["headers"]
    email = {s["category"]: s for s in client.get("/api/v1/integrations", headers=headers).json()}["email"]
    assert email["configured"] is False
    assert email["status"] == "not_configured"
    assert "EMAIL_ALLOW_REAL_SEND=true" in email["note"]
    assert "RESEND_API_KEY" in email["note"]
