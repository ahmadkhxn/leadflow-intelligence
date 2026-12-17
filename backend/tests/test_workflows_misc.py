"""Workflow cancel, campaigns, integrations, audit, analytics and delivery failure handling."""
from app.core.config import get_settings
from app.core.errors import PermanentProviderError, TransientProviderError
from app.services import email_delivery
from tests.conftest import register, small_rows, upload_csv


def test_cancel_waiting_workflow(client):
    auth = register(client)
    headers = auth["headers"]
    res = upload_csv(client, headers, small_rows("cancel"))
    wf_id = res.json()["workflow_execution_id"]

    cancelled = client.post(f"/api/v1/workflows/{wf_id}/cancel", headers=headers)
    assert cancelled.status_code == 200
    body = cancelled.json()
    assert body["status"] == "cancelled"
    assert any(s["status"] == "cancelled" for s in body["steps"])
    # Cancelled workflows cannot be resumed or cancelled again
    assert client.post(f"/api/v1/workflows/{wf_id}/resume", headers=headers).status_code == 409
    assert client.post(f"/api/v1/workflows/{wf_id}/cancel", headers=headers).status_code == 409
    # Drafts remain reviewable, but approving them does not restart the cancelled workflow
    drafts = client.get("/api/v1/drafts", headers=headers).json()["items"]
    client.post(f"/api/v1/drafts/{drafts[0]['id']}/approve", headers=headers)
    wf = client.get(f"/api/v1/workflows/{wf_id}", headers=headers).json()
    assert wf["status"] == "cancelled"


def test_campaign_crud_and_import_with_campaign(client):
    auth = register(client)
    headers = auth["headers"]
    created = client.post("/api/v1/campaigns", headers=headers, json={
        "name": "Q1 Founders",
        "objective": "Book product demos with founders",
        "tone": "direct",
        "email_length": "short",
    })
    assert created.status_code == 201, created.text
    campaign = created.json()
    assert campaign["tone"] == "direct"

    upd = client.patch(f"/api/v1/campaigns/{campaign['id']}", headers=headers, json={"tone": "friendly"})
    assert upd.status_code == 200
    assert upd.json()["tone"] == "friendly"

    res = upload_csv(client, headers, small_rows("camp"), campaign_id=campaign["id"])
    assert res.status_code == 202, res.text

    drafts = client.get(f"/api/v1/drafts?campaign_id={campaign['id']}", headers=headers).json()
    assert drafts["total"] == 2
    for d in drafts["items"]:
        assert d["campaign_id"] == campaign["id"]
        # "short" length keeps the body compact and includes the direct CTA
        assert d["cta"]
        assert len(d["body"]) < 900

    # Campaign with drafts cannot be deleted
    assert client.delete(f"/api/v1/campaigns/{campaign['id']}", headers=headers).status_code == 409

    # Unknown campaign id is rejected at upload
    import uuid

    bad = upload_csv(client, headers, small_rows("camp2"), campaign_id=str(uuid.uuid4()))
    assert bad.status_code == 404

    # Campaigns are tenant scoped
    other = register(client)
    assert client.get(f"/api/v1/campaigns/{campaign['id']}", headers=other["headers"]).status_code == 404
    assert client.get(f"/api/v1/drafts?campaign_id={campaign['id']}", headers=other["headers"]).json()["total"] == 0


def test_integrations_status_and_test(client):
    auth = register(client)
    headers = auth["headers"]
    statuses = client.get("/api/v1/integrations", headers=headers).json()
    by_category = {s["category"]: s for s in statuses}
    assert set(by_category) == {"enrichment", "llm", "email"}
    assert by_category["enrichment"]["provider"] == "mock"
    assert by_category["enrichment"]["configured"] is True
    assert by_category["llm"]["provider"] == "template"
    assert by_category["email"]["provider"] == "mock"

    tested = client.post("/api/v1/integrations/email/test", headers=headers)
    assert tested.status_code == 200
    body = tested.json()
    assert body["status"] == "connected"
    assert body["last_checked_at"] is not None
    # The note never contains credentials
    assert "token" not in body["note"].lower() or "set gmail_access_token" in body["note"].lower()

    assert client.post("/api/v1/integrations/unknown/test", headers=headers).status_code == 404


def test_audit_log_and_analytics_after_full_flow(client):
    auth = register(client)
    headers = auth["headers"]
    res = upload_csv(client, headers, small_rows("stats"))
    assert res.status_code == 202
    drafts = client.get("/api/v1/drafts", headers=headers).json()["items"]
    bulk = client.post("/api/v1/drafts/bulk-approve", headers=headers, json={"all_pending": True})
    assert bulk.status_code == 200
    assert bulk.json()["pending_remaining"] == 0

    summary = client.get("/api/v1/analytics/summary", headers=headers).json()
    assert summary["total_leads"] == 2
    assert summary["total_companies"] == 2
    assert summary["enriched_companies"] == 2
    assert summary["unscored_leads"] == 0
    assert summary["average_score"] is not None
    assert summary["funnel"] == {"leads": 2, "enriched": 2, "scored": 2, "drafted": 2, "approved": 2, "sent": 2}
    priority = {p["label"]: p["count"] for p in summary["priority_distribution"]}
    assert sum(priority.values()) == 2
    assert set(priority) == {"high", "medium", "low"}
    assert sum(h["count"] for h in summary["score_histogram"]) == 2
    assert {i["label"] for i in summary["industry_distribution"]} == {"SaaS", "Healthcare"}
    assert sum(c["count"] for c in summary["country_distribution"]) == 2
    assert any(w["label"] == "completed" and w["count"] == 1 for w in summary["workflow_status_counts"])

    logs = client.get("/api/v1/audit-logs", headers=headers).json()
    actions = {log["action"] for log in logs["items"]}
    assert {"auth.register", "import.created", "workflow.completed", "draft.approved", "draft.bulk_approved", "email.sent"} <= actions
    # Audit details never include secrets or full bodies
    for log in logs["items"]:
        text = str(log.get("details") or "")
        assert auth["password"] not in text

    filtered = client.get("/api/v1/audit-logs?action=email.sent", headers=headers).json()
    assert filtered["total"] == 2


class FlakyProvider(email_delivery.EmailProvider):
    name = "mock"

    def __init__(self, failures: int, permanent: bool = False) -> None:
        self.failures = failures
        self.permanent = permanent
        self.calls = 0

    def send(self, recipient: str, subject: str, body: str) -> str:
        self.calls += 1
        if self.calls <= self.failures:
            if self.permanent:
                raise PermanentProviderError("Mailbox rejected the message")
            raise TransientProviderError("Mail server temporarily unavailable")
        return f"flaky-{self.calls}"


def test_outbox_retries_transient_delivery_failure(client, monkeypatch):
    provider = FlakyProvider(failures=2)
    monkeypatch.setattr(email_delivery, "get_email_provider", lambda: provider)
    auth = register(client)
    headers = auth["headers"]
    assert upload_csv(client, headers, small_rows("flaky")[:1]).status_code == 202
    draft = client.get("/api/v1/drafts", headers=headers).json()["items"][0]
    # Approving the only pending draft resumes the workflow, which queues delivery via the outbox.
    # The provider fails twice with a transient error and succeeds on the third attempt.
    approved = client.post(f"/api/v1/drafts/{draft['id']}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    detail = client.get(f"/api/v1/drafts/{draft['id']}", headers=headers).json()
    assert detail["status"] == "sent"
    delivery = detail["deliveries"][0]
    assert delivery["status"] == "sent"
    assert delivery["attempt"] == 3
    assert delivery["provider_message_id"] == "flaky-3"
    assert provider.calls == 3


def test_outbox_permanent_delivery_failure_can_be_resent(client, monkeypatch):
    provider = FlakyProvider(failures=1, permanent=True)
    monkeypatch.setattr(email_delivery, "get_email_provider", lambda: provider)
    auth = register(client)
    headers = auth["headers"]
    assert upload_csv(client, headers, small_rows("permfail")[:1]).status_code == 202
    draft = client.get("/api/v1/drafts", headers=headers).json()["items"][0]
    approved = client.post(f"/api/v1/drafts/{draft['id']}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    body = client.get(f"/api/v1/drafts/{draft['id']}", headers=headers).json()
    assert body["status"] == "failed"
    delivery = body["deliveries"][0]
    assert delivery["status"] == "failed"
    assert "rejected" in delivery["error"].lower()
    assert delivery["attempt"] == 1  # permanent errors are not retried
    assert provider.calls == 1

    # Explicit resend reuses the same delivery record (same approved version)
    resent = client.post(f"/api/v1/drafts/{draft['id']}/send", headers=headers)
    assert resent.status_code == 200
    body = resent.json()
    assert body["status"] == "sent"
    assert len(body["deliveries"]) == 1
    assert body["deliveries"][0]["status"] == "sent"
    assert body["deliveries"][0]["attempt"] == 2


def test_email_delivery_uses_approved_snapshot_not_later_edits(client, monkeypatch):
    captured = {}

    class CaptureProvider(email_delivery.EmailProvider):
        name = "mock"

        def send(self, recipient: str, subject: str, body: str) -> str:
            captured["subject"] = subject
            captured["body"] = body
            return "captured-1"

    monkeypatch.setattr(email_delivery, "get_email_provider", lambda: CaptureProvider())
    settings = get_settings()
    settings.email_max_attempts = 1
    auth = register(client)
    headers = auth["headers"]
    assert upload_csv(client, headers, small_rows("snap")[:1]).status_code == 202
    draft = client.get("/api/v1/drafts", headers=headers).json()["items"][0]
    client.patch(f"/api/v1/drafts/{draft['id']}", headers=headers, json={"subject": "Approved subject", "body": "Approved body text."})
    approved = client.post(f"/api/v1/drafts/{draft['id']}/approve", headers=headers)
    assert approved.status_code == 200, approved.text
    final = client.get(f"/api/v1/drafts/{draft['id']}", headers=headers).json()
    assert final["status"] == "sent"
    assert final["approved_version"] == 2
    assert captured["subject"] == "Approved subject"
    assert "Approved body text." in captured["body"]
    # Editing afterwards is blocked because the draft is sent
    assert client.patch(f"/api/v1/drafts/{draft['id']}", headers=headers, json={"subject": "Changed later"}).status_code == 409
