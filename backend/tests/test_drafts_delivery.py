"""Draft editing, approval gate, bulk approve, outbox delivery and idempotency."""
from tests.conftest import register, small_rows, upload_csv


def _import_and_wait(client, prefix="flow"):
    auth = register(client)
    res = upload_csv(client, auth["headers"], small_rows(prefix))
    assert res.status_code == 202, res.text
    wf_id = res.json()["workflow_execution_id"]
    wf = client.get(f"/api/v1/workflows/{wf_id}", headers=auth["headers"]).json()
    assert wf["status"] == "waiting_approval", wf.get("error")
    drafts = client.get("/api/v1/drafts", headers=auth["headers"]).json()
    assert drafts["total"] == 2
    return auth, wf_id, drafts["items"]


def test_draft_cannot_be_sent_before_approval(client):
    auth, wf_id, drafts = _import_and_wait(client)
    headers = auth["headers"]
    draft = drafts[0]
    assert draft["status"] == "pending_approval"
    res = client.post(f"/api/v1/drafts/{draft['id']}/send", headers=headers)
    assert res.status_code == 409
    assert client.get("/api/v1/deliveries", headers=headers).json()["total"] == 0
    # Workflow stays paused while drafts are pending
    resume = client.post(f"/api/v1/workflows/{wf_id}/resume", headers=headers)
    assert resume.status_code == 409
    assert "pending approval" in resume.json()["error"]["message"]


def test_edit_creates_version_and_resets_approval(client):
    auth, wf_id, drafts = _import_and_wait(client, "edit")
    headers = auth["headers"]
    draft = drafts[0]
    did = draft["id"]

    approved = client.post(f"/api/v1/drafts/{did}/approve", headers=headers)
    assert approved.status_code == 200
    body = approved.json()
    assert body["status"] == "approved"
    assert body["approved_version"] == 1
    assert body["approved_subject"] == body["subject"]
    assert body["approved_body"] == body["body"]

    # Edit after approval -> new version, back to pending, approval snapshot cleared
    edited = client.patch(f"/api/v1/drafts/{did}", headers=headers, json={"subject": "Edited subject line", "body": "Edited body text for the prospect."})
    assert edited.status_code == 200
    body = edited.json()
    assert body["status"] == "pending_approval"
    assert body["version"] == 2
    assert body["approved_version"] is None
    assert body["approved_subject"] is None
    assert len(body["versions"]) == 2
    assert body["versions"][0]["version"] == 2
    assert body["versions"][1]["version"] == 1

    # Not sendable until approved again
    assert client.post(f"/api/v1/drafts/{did}/send", headers=headers).status_code == 409

    # Approve version 2 and send
    approved2 = client.post(f"/api/v1/drafts/{did}/approve", headers=headers).json()
    assert approved2["approved_version"] == 2
    assert approved2["approved_subject"] == "Edited subject line"
    assert approved2["approved_body"] == "Edited body text for the prospect."

    sent = client.post(f"/api/v1/drafts/{did}/send", headers=headers)
    assert sent.status_code == 200, sent.text
    sent_body = sent.json()
    assert sent_body["status"] == "sent"
    assert sent_body["sent_at"] is not None
    delivery = sent_body["deliveries"][0]
    assert delivery["status"] == "sent"
    assert delivery["provider"] == "mock"
    assert delivery["provider_message_id"].startswith("mock-")
    assert delivery["approved_version"] == 2
    assert delivery["recipient"] == draft["lead_email"]

    # Sent drafts are locked for editing and rejecting
    assert client.patch(f"/api/v1/drafts/{did}", headers=headers, json={"subject": "x"}).status_code == 409
    assert client.post(f"/api/v1/drafts/{did}/reject", headers=headers).status_code == 409

    # Sending again is idempotent: same record, no second delivery row
    again = client.post(f"/api/v1/drafts/{did}/send", headers=headers)
    assert again.status_code in (409, 200)
    if again.status_code == 200:
        assert len(again.json()["deliveries"]) == 1
    assert client.get(f"/api/v1/deliveries?draft_id={did}", headers=headers).json()["total"] == 1


def test_bulk_approve_resumes_workflow_and_sends_all(client):
    auth, wf_id, drafts = _import_and_wait(client, "bulk")
    headers = auth["headers"]
    # Approve one normally, bulk approve the remaining pending ones
    first = client.post(f"/api/v1/drafts/{drafts[0]['id']}/approve", headers=headers).json()
    assert first["status"] == "approved"  # workflow still waiting because draft 2 is pending
    wf = client.get(f"/api/v1/workflows/{wf_id}", headers=headers).json()
    assert wf["status"] == "waiting_approval"

    bulk = client.post("/api/v1/drafts/bulk-approve", headers=headers, json={"all_pending": True})
    assert bulk.status_code == 200, bulk.text
    assert bulk.json()["approved"] == 1
    assert bulk.json()["pending_remaining"] == 0

    # The workflow resumed and completed, and both emails were sent through the outbox
    wf = client.get(f"/api/v1/workflows/{wf_id}", headers=headers).json()
    assert wf["status"] == "completed", wf.get("error")
    steps = {s["name"]: s for s in wf["steps"]}
    assert steps["send_approved_emails"]["status"] == "succeeded"
    assert steps["send_approved_emails"]["output_metadata"]["queued"] == 2  # both approved drafts were queued by the workflow
    all_drafts = client.get("/api/v1/drafts", headers=headers).json()["items"]
    assert all(d["status"] == "sent" for d in all_drafts), [(d["status"]) for d in all_drafts]
    deliveries = client.get("/api/v1/deliveries", headers=headers).json()
    assert deliveries["total"] == 2
    assert {d["status"] for d in deliveries["items"]} == {"sent"}

    summary = client.get("/api/v1/analytics/summary", headers=headers).json()
    assert summary["funnel"]["sent"] == 2
    assert summary["funnel"]["approved"] == 2
    assert summary["draft_status_counts"] == [{"label": "sent", "count": 2}]
    assert summary["delivery_status_counts"] == [{"label": "sent", "count": 2}]


def test_rejected_draft_is_not_sent_and_workflow_completes(client):
    auth, wf_id, drafts = _import_and_wait(client, "reject")
    headers = auth["headers"]
    r1 = client.post(f"/api/v1/drafts/{drafts[0]['id']}/reject", headers=headers, json={"reason": "Not relevant"})
    assert r1.status_code == 200
    assert r1.json()["status"] == "rejected"
    r2 = client.post(f"/api/v1/drafts/{drafts[1]['id']}/reject", headers=headers)
    assert r2.status_code == 200
    wf = client.get(f"/api/v1/workflows/{wf_id}", headers=headers).json()
    assert wf["status"] == "completed"
    assert client.get("/api/v1/deliveries", headers=headers).json()["total"] == 0
    steps = {s["name"]: s for s in wf["steps"]}
    assert steps["wait_for_approval"]["output_metadata"]["rejected"] == 2


def test_draft_generation_is_personalized_and_sender_safe(client):
    auth = register(client)
    headers = auth["headers"]
    rows = small_rows("persona")
    rows[0]["contact_name"] = "Maya Chen"
    rows[0]["job_title"] = "Head of Revenue Operations"
    rows[0]["company_name"] = "Persona Cloud"
    rows[0]["contact_email"] = "maya@personacloud.io"
    rows[0]["company_website"] = "personacloud.io"
    assert upload_csv(client, headers, rows).status_code == 202
    drafts = client.get("/api/v1/drafts?search=Maya", headers=headers).json()["items"]
    assert len(drafts) == 1
    d = drafts[0]
    assert "Maya" in d["body"]
    assert "Persona Cloud" in d["body"]
    assert d["generation_method"] in ("template", "llm", "template_fallback")
    assert d["cta"]
    assert d["subject"]
