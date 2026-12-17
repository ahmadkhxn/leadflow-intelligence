"""Enrichment, retry with simulated timeout, permanent failure, workflow retry API, scoring."""
from app.core.config import get_settings
from app.core.redis_client import get_redis
from tests.conftest import register, small_rows, upload_csv


def test_enrichment_recovers_after_simulated_timeout(client):
    """External API times out on the first attempt, the step retries and recovers."""
    settings = get_settings()
    settings.enrichment_simulate_failure = True
    settings.enrichment_fail_first_attempts = 1
    get_redis().flushdb()
    auth = register(client)
    res = upload_csv(client, auth["headers"], small_rows("retry"))
    assert res.status_code == 202
    wf_id = res.json()["workflow_execution_id"]

    wf = client.get(f"/api/v1/workflows/{wf_id}", headers=auth["headers"]).json()
    assert wf["status"] == "waiting_approval", wf.get("error")
    steps = {s["name"]: s for s in wf["steps"]}
    enrich = steps["enrich_companies"]
    assert enrich["status"] == "succeeded"
    assert enrich["attempt"] == 2
    history = enrich["retry_history"]
    assert len(history) == 1
    assert "timeout" in history[0]["error"].lower()
    assert history[0]["attempt"] == 1 and history[0]["retryable"] is True
    assert enrich["output_metadata"]["companies_enriched"] == 2
    assert enrich["output_metadata"]["records_failed"] == 0  # the successful attempt had no failures

    # The failed attempt and the successful attempts are both recorded in the enrichment history
    leads = client.get("/api/v1/leads", headers=auth["headers"]).json()["items"]
    all_statuses = []
    for lead in leads:
        company_id = lead["company"]["id"]
        detail = client.get(f"/api/v1/companies/{company_id}", headers=auth["headers"]).json()
        all_statuses.extend(r["status"] for r in detail["enrichment"])
    assert all_statuses.count("failed") == 1
    assert all_statuses.count("success") == 2
    failed_record = client.get(f"/api/v1/companies/{leads[0]['company']['id']}", headers=auth["headers"]).json()["enrichment"]
    if not any(r["status"] == "failed" for r in failed_record):
        failed_record = client.get(f"/api/v1/companies/{leads[1]['company']['id']}", headers=auth["headers"]).json()["enrichment"]
    failed = next(r for r in failed_record if r["status"] == "failed")
    assert "timeout" in (failed["error"] or "").lower()
    assert any(r["status"] == "success" for r in failed_record)
    # Enriched fields are filled on the company
    lead_full = client.get(f"/api/v1/leads/{leads[0]['id']}", headers=auth["headers"])
    assert lead_full.status_code == 200
    company = lead_full.json()["company"]
    assert company["description"]
    assert company["employee_count"] is not None

    # The scores use enriched data and include an explainable breakdown
    score = leads[0]["latest_score"]
    assert score is not None
    assert 0 <= score["score"] <= 100
    breakdown = score["breakdown"]
    for key in ("job_title", "company_fit", "industry_fit", "data_completeness", "contactability"):
        assert key in breakdown and "points" in breakdown[key] and "reason" in breakdown[key]
    assert breakdown["total"] == score["score"]
    settings.enrichment_simulate_failure = False


def test_enrichment_exhausts_retries_then_manual_retry_recovers(client):
    settings = get_settings()
    settings.enrichment_simulate_failure = True
    settings.enrichment_fail_first_attempts = 10  # more failures than max attempts
    get_redis().flushdb()
    auth = register(client)
    res = upload_csv(client, auth["headers"], small_rows("fail"))
    assert res.status_code == 202
    wf_id = res.json()["workflow_execution_id"]

    wf = client.get(f"/api/v1/workflows/{wf_id}", headers=auth["headers"]).json()
    assert wf["status"] == "failed"
    steps = {s["name"]: s for s in wf["steps"]}
    enrich = steps["enrich_companies"]
    assert enrich["status"] == "failed"
    assert enrich["attempt"] == 3  # ENRICHMENT_MAX_ATTEMPTS
    assert len(enrich["retry_history"]) == 3
    # Steps after the failed one were never started (no step row yet)
    assert "calculate_scores" not in steps
    assert "generate_email_drafts" not in steps
    assert steps["save_leads"]["status"] == "succeeded"
    # Imported data is kept even though the workflow failed later
    assert client.get("/api/v1/leads", headers=auth["headers"]).json()["total"] == 2

    # Resume without fixing -> fails again (no infinite loop), still failed
    # Fix the provider and use the retry API
    settings.enrichment_simulate_failure = False
    retried = client.post(f"/api/v1/workflows/{wf_id}/retry", headers=auth["headers"])
    assert retried.status_code == 200, retried.text
    wf = retried.json()
    assert wf["status"] == "waiting_approval", wf.get("error")
    steps = {s["name"]: s for s in wf["steps"]}
    assert steps["enrich_companies"]["status"] == "succeeded"
    assert steps["generate_email_drafts"]["status"] == "succeeded"
    # Earlier successful steps were not re-run
    assert steps["save_leads"]["attempt"] == 1
    assert steps["enrich_companies"]["attempt"] == 1  # attempt counter reset by retry


def test_permanent_provider_error_is_not_retried(client):
    settings = get_settings()
    settings.enrichment_provider = "generic"
    settings.enrichment_api_url = ""  # misconfiguration -> permanent error
    auth = register(client)
    res = upload_csv(client, auth["headers"], small_rows("perm"))
    assert res.status_code == 202
    wf = client.get(f"/api/v1/workflows/{res.json()['workflow_execution_id']}", headers=auth["headers"]).json()
    assert wf["status"] == "failed"
    enrich = {s["name"]: s for s in wf["steps"]}["enrich_companies"]
    assert enrich["status"] == "failed"
    assert enrich["attempt"] == 1  # no retries for a permanent error
    settings.enrichment_provider = "mock"


def test_scoring_profiles_crud_rescore_and_explainability(client):
    auth = register(client)
    headers = auth["headers"]
    assert upload_csv(client, headers, small_rows("score")).status_code == 202

    profiles = client.get("/api/v1/scoring-profiles", headers=headers).json()
    assert len(profiles) == 1
    default = profiles[0]
    assert default["is_default"] is True
    assert default["name"] == "Default ICP Fit"

    # Create a strict profile targeting only Fintech
    created = client.post("/api/v1/scoring-profiles", headers=headers, json={
        "name": "Fintech ICP",
        "description": "Only fintech companies",
        "weights": {"job_title": 20, "company_fit": 10, "industry_fit": 50, "data_completeness": 10, "contactability": 10},
        "criteria": {"target_industries": ["Fintech"], "target_employee_min": 500, "target_employee_max": 5000},
    })
    assert created.status_code == 201, created.text
    profile = created.json()
    assert profile["version"] == 1

    # Duplicate name and invalid weights are rejected
    assert client.post("/api/v1/scoring-profiles", headers=headers, json={"name": "Fintech ICP", "weights": {"job_title": 1}}).status_code == 409
    assert client.post("/api/v1/scoring-profiles", headers=headers, json={"name": "Bad", "weights": {"nope": 10}}).status_code == 422
    assert client.post("/api/v1/scoring-profiles", headers=headers, json={"name": "Zero", "weights": {"job_title": 0}}).status_code == 422

    # Update increments the version; set default switches the flag
    upd = client.patch(f"/api/v1/scoring-profiles/{profile['id']}", headers=headers, json={"weights": {"job_title": 20, "company_fit": 10, "industry_fit": 60, "data_completeness": 5, "contactability": 5}})
    assert upd.status_code == 200
    assert upd.json()["version"] == 2
    assert client.post(f"/api/v1/scoring-profiles/{profile['id']}/set-default", headers=headers).json()["is_default"] is True

    before = client.get("/api/v1/leads", headers=headers).json()["items"]
    old_scores = {l["id"]: l["latest_score"]["score"] for l in before}

    rescored = client.post("/api/v1/scoring/rescore", headers=headers, json={"profile_id": profile["id"]})
    assert rescored.status_code == 200
    assert rescored.json()["scored"] == 2
    assert rescored.json()["profile_version"] == 2

    after = client.get("/api/v1/leads", headers=headers).json()["items"]
    for lead in after:
        assert lead["latest_score"]["profile_name"] == "Fintech ICP"
        assert lead["latest_score"]["profile_version"] == 2
    # SaaS / Healthcare leads score lower under the Fintech-only profile
    assert all(lead["latest_score"]["score"] < old_scores[lead["id"]] for lead in after)

    # Default profile cannot be deleted; non-default can
    all_profiles = client.get("/api/v1/scoring-profiles", headers=headers).json()
    default_id = next(p["id"] for p in all_profiles if p["is_default"])
    other_id = next(p["id"] for p in all_profiles if not p["is_default"])
    assert default_id == profile["id"]
    assert client.delete(f"/api/v1/scoring-profiles/{default_id}", headers=headers).status_code == 409
    assert client.delete(f"/api/v1/scoring-profiles/{other_id}", headers=headers).status_code == 204


def test_lead_detail_update_and_delete(client):
    auth = register(client)
    headers = auth["headers"]
    assert upload_csv(client, headers, small_rows("edit")).status_code == 202
    leads = client.get("/api/v1/leads?sort=contact&order=asc", headers=headers).json()["items"]
    lead = leads[0]
    lead_id = lead["id"]

    detail = client.get(f"/api/v1/leads/{lead_id}", headers=headers).json()
    assert detail["original_data"]["contact_email"]
    assert len(detail["score_history"]) >= 1
    assert len(detail["drafts"]) == 1

    upd = client.patch(f"/api/v1/leads/{lead_id}", headers=headers, json={"job_title": "Chief Executive Officer", "contact_email": "new@example.com"})
    assert upd.status_code == 200
    assert upd.json()["contact_email"] == "new@example.com"
    assert client.patch(f"/api/v1/leads/{lead_id}", headers=headers, json={"contact_email": "bad"}).status_code == 422

    # Search and filters
    assert client.get("/api/v1/leads?search=edit", headers=headers).json()["total"] == 2
    assert client.get("/api/v1/leads?search=no-such-company", headers=headers).json()["total"] == 0
    filtered = client.get("/api/v1/leads?priority=high", headers=headers).json()
    assert all(i["latest_score"]["priority"] == "high" for i in filtered["items"])

    # Delete
    assert client.delete(f"/api/v1/leads/{lead_id}", headers=headers).status_code == 204
    assert client.get(f"/api/v1/leads/{lead_id}", headers=headers).status_code == 404
    assert client.get("/api/v1/leads", headers=headers).json()["total"] == 1
