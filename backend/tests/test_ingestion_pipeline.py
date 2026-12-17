"""Ingestion, cleaning, dedupe, upload validation and tenant isolation."""
from tests.conftest import make_csv, register, small_rows, upload_csv


def test_upload_validation_errors(client):
    auth = register(client)

    # Wrong file type
    res = client.post("/api/v1/imports", headers=auth["headers"], files={"file": ("leads.txt", b"company_name\nAcme", "text/plain")})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "validation_error"

    # Missing required column
    bad = make_csv([{"organisation_name": "Acme"}], columns=["organisation_name"])
    res = client.post("/api/v1/imports", headers=auth["headers"], files={"file": ("bad.csv", bad, "text/csv")})
    assert res.status_code == 422
    assert "company_name" in res.json()["error"]["message"]

    # Empty file
    res = client.post("/api/v1/imports", headers=auth["headers"], files={"file": ("empty.csv", b"", "text/csv")})
    assert res.status_code == 422

    # Header only
    res = client.post("/api/v1/imports", headers=auth["headers"], files={"file": ("h.csv", b"company_name,email\n", "text/csv")})
    assert res.status_code == 422


def test_import_cleans_validates_dedupes_and_is_idempotent(client):
    auth = register(client)
    headers = auth["headers"]
    rows = [
        {
            "Company Name": "  Brightloop   Labs  ",
            "Website": "https://www.Brightloop.io/about",
            "Industry": "SaaS",
            "Country": "United States",
            "Name": "Jane  Doe",
            "Email": "  JANE@Brightloop.io ",
            "Title": "VP of Sales",
        },
        {   # duplicate of the row above (same email, different case)
            "Company Name": "Brightloop Labs Inc",
            "Website": "brightloop.io",
            "Industry": "SaaS",
            "Email": "jane@brightloop.io",
            "Name": "Jane Doe",
        },
        {   # invalid email -> rejected row
            "Company Name": "Broken Row Co",
            "Email": "not-an-email",
            "Name": "Bob",
        },
        {   # missing company name -> rejected row
            "Company Name": "",
            "Email": "x@somewhere.com",
            "Name": "No Company",
        },
        {   # second valid company and lead, fuzzy name match against an existing company is tested below
            "Company Name": "Nimbus Health",
            "Website": "nimbushealth.com",
            "Industry": "Healthcare",
            "Country": "Germany",
            "Name": "Karl Weber",
            "Email": "karl@nimbushealth.com",
            "Title": "Head of Marketing",
        },
    ]
    res = upload_csv(client, headers, rows, filename="leads.csv")
    assert res.status_code == 202, res.text
    payload = res.json()
    job = payload["import_job"]

    # The workflow runs inline in eager mode and pauses for approval.
    wf = client.get(f"/api/v1/workflows/{payload['workflow_execution_id']}", headers=headers)
    assert wf.status_code == 200
    wf_body = wf.json()
    assert wf_body["status"] == "waiting_approval", wf_body
    steps = {s["name"]: s for s in wf_body["steps"]}
    assert steps["validate_file"]["status"] == "succeeded"
    assert steps["clean_records"]["status"] == "succeeded"
    assert steps["detect_duplicates"]["status"] == "succeeded"
    assert steps["save_leads"]["status"] == "succeeded"
    assert steps["wait_for_approval"]["status"] == "waiting"
    assert steps["wait_for_approval"]["output_metadata"]["pending"] == 2

    job = client.get(f"/api/v1/imports/{job['id']}", headers=headers).json()
    assert job["status"] == "completed"
    assert job["total_rows"] == 5
    assert job["invalid_rows"] == 2
    assert job["duplicate_rows"] == 1
    assert job["created_rows"] == 2
    assert job["updated_rows"] == 0
    assert job["valid_rows"] == 2
    report = job["report"]
    assert report["companies_created"] == 2
    assert len(report["invalid_examples"]) == 2

    # Leads are cleaned
    leads = client.get("/api/v1/leads", headers=headers).json()
    assert leads["total"] == 2
    by_email = {l["contact_email"]: l for l in leads["items"]}
    assert "jane@brightloop.io" in by_email
    jane = by_email["jane@brightloop.io"]
    assert jane["contact_name"] == "Jane Doe"
    assert jane["company"]["name"] == "Brightloop Labs"
    assert jane["company"]["domain"] == "brightloop.io"
    assert jane["latest_score"] is not None
    assert jane["latest_score"]["priority"] in ("high", "medium", "low")
    assert jane["latest_draft_status"] == "pending_approval"

    # Re-importing the same file updates in place (idempotent), no duplicates created
    res2 = upload_csv(client, headers, rows, filename="leads.csv")
    assert res2.status_code == 202
    job2 = client.get(f"/api/v1/imports/{res2.json()['import_job']['id']}", headers=headers).json()
    assert job2["created_rows"] == 0
    assert job2["updated_rows"] == 0  # nothing changed
    assert job2["duplicate_rows"] == 1
    leads2 = client.get("/api/v1/leads", headers=headers).json()
    assert leads2["total"] == 2
    assert client.get("/api/v1/companies", headers=headers).json()["total"] == 2


def test_fuzzy_company_match_is_flagged_for_review(client):
    auth = register(client)
    headers = auth["headers"]
    first = [{
        "company_name": "Northwind Robotics",
        "company_website": "northwind-robotics.com",
        "country": "United States",
        "contact_name": "Ann Lee",
        "contact_email": "ann@northwind-robotics.com",
        "job_title": "CTO",
    }]
    assert upload_csv(client, headers, first).status_code == 202

    # Different country and no website -> different dedupe key, but the name is a close match.
    second = [{
        "company_name": "Northwind Robotics Limited",
        "country": "Canada",
        "contact_name": "Ben Roy",
        "contact_email": "ben@northwind-robotics.ca",
        "job_title": "Manager",
    }]
    res = upload_csv(client, headers, second)
    assert res.status_code == 202
    job = client.get(f"/api/v1/imports/{res.json()['import_job']['id']}", headers=headers).json()
    assert job["report"]["review_flags"], job["report"]
    flagged = client.get("/api/v1/companies?needs_review=true", headers=headers).json()
    assert flagged["total"] >= 1
    assert any(c["name"] == "Northwind Robotics Limited" for c in flagged["items"])


def test_tenant_isolation(client):
    alice = register(client)
    bob = register(client)
    res = upload_csv(client, alice["headers"], small_rows("acme"))
    assert res.status_code == 202
    wf_id = res.json()["workflow_execution_id"]
    alice_leads = client.get("/api/v1/leads", headers=alice["headers"]).json()["items"]
    assert len(alice_leads) == 2
    lead_id = alice_leads[0]["id"]
    draft = client.get("/api/v1/drafts", headers=alice["headers"]).json()["items"][0]

    # Bob sees nothing from Alice
    assert client.get("/api/v1/leads", headers=bob["headers"]).json()["total"] == 0
    assert client.get(f"/api/v1/leads/{lead_id}", headers=bob["headers"]).status_code == 404
    assert client.patch(f"/api/v1/leads/{lead_id}", headers=bob["headers"], json={"contact_name": "Hacked"}).status_code == 404
    assert client.delete(f"/api/v1/leads/{lead_id}", headers=bob["headers"]).status_code == 404
    assert client.get(f"/api/v1/workflows/{wf_id}", headers=bob["headers"]).status_code == 404
    assert client.post(f"/api/v1/workflows/{wf_id}/cancel", headers=bob["headers"]).status_code == 404
    assert client.get(f"/api/v1/drafts/{draft['id']}", headers=bob["headers"]).status_code == 404
    assert client.post(f"/api/v1/drafts/{draft['id']}/approve", headers=bob["headers"]).status_code == 404
    assert client.post(f"/api/v1/drafts/{draft['id']}/send", headers=bob["headers"]).status_code == 404
    assert client.get(f"/api/v1/imports/{res.json()['import_job']['id']}", headers=bob["headers"]).status_code == 404
    assert client.get("/api/v1/companies", headers=bob["headers"]).json()["total"] == 0
    assert client.get("/api/v1/deliveries", headers=bob["headers"]).json()["total"] == 0
    bob_logs = client.get("/api/v1/audit-logs", headers=bob["headers"]).json()["items"]
    assert all(log["user_id"] == bob["user"]["id"] for log in bob_logs)
    assert all(log["action"].startswith("auth.") for log in bob_logs)
    summary = client.get("/api/v1/analytics/summary", headers=bob["headers"]).json()
    assert summary["total_leads"] == 0
    assert summary["total_companies"] == 0
