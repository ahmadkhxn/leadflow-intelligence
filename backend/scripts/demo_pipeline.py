#!/usr/bin/env python3
"""End-to-end demo of the LeadFlow pipeline against a running API.

What it does:
1. Registers a fresh demo user.
2. Builds a deterministic CSV with 100 synthetic leads, plus 1 in-file duplicate and 2 invalid rows.
3. Uploads the CSV -> creates an import job and a lead_pipeline workflow.
4. Waits while the workflow runs: validate -> clean -> dedupe -> save -> enrich -> score -> draft -> wait for approval.
   The API must run with ENRICHMENT_SIMULATE_FAILURE=true so the first enrichment attempt times out once,
   the step retries with backoff, and recovers on the next attempt.
5. Checks the failure/retry evidence, then approves all 100 drafts (bulk approve).
6. Waits for the workflow to resume, complete, and deliver all emails through the outbox (mock email provider).
7. Verifies the funnel and prints a summary.

Exit code 0 means every check passed.
"""
import csv
import io
import json
import os
import sys
import time
import uuid
from pathlib import Path

import httpx

BASE_URL = os.environ.get("LEADFLOW_API_URL", "http://127.0.0.1:8000")
API = f"{BASE_URL}/api/v1"
ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = ROOT / "demo"

FIRST_NAMES = ["Ava", "Liam", "Maya", "Noah", "Zoe", "Ethan", "Priya", "Lucas", "Sofia", "Mateo", "Nora", "Omar", "Iris", "Hugo", "Lena"]
LAST_NAMES = ["Chen", "Patel", "Novak", "Silva", "Kim", "Okafor", "Muller", "Rossi", "Dubois", "Tanaka", "Lopez", "Haddad", "Berg", "Kowalski", "Fischer", "Moreau", "Bianchi", "Ivanov", "Costa", "Nair"]
COMPANY_PREFIX = ["North", "Blue", "Vertex", "Bright", "Cobalt", "Orbit", "Summit", "Nova", "Pulse", "Quartz", "Atlas", "Ember", "Harbor", "Lumen", "Kestrel", "Iron", "Sable", "Juniper", "Delta", "Echo"]
COMPANY_SUFFIX = ["Labs", "Systems", "Cloud", "Health", "Works", "Dynamics", "Analytics", "Robotics", "Digital", "Logistics"]
INDUSTRIES = ["SaaS", "Fintech", "E-commerce", "Healthcare", "Logistics", "Cybersecurity", "Artificial Intelligence", "Manufacturing"]
SIZES = ["1-10", "11-50", "51-200", "201-500", "501-1000", "1001-5000"]
COUNTRIES = ["United States", "United Kingdom", "Germany", "Canada", "India", "Australia", "Singapore", "Netherlands"]
TITLES = [
    "Founder & CEO", "Head of Marketing", "VP of Sales", "Marketing Manager", "Operations Director",
    "Chief Revenue Officer", "Growth Lead", "Revenue Operations Manager", "Senior Software Engineer",
    "Sales Development Representative",
]
SOURCES = ["conference", "webinar", "linkedin", "referral", "content_download"]
COLUMNS = ["company_name", "company_website", "industry", "company_size", "country", "contact_name", "contact_email", "job_title", "linkedin_url", "source"]


def build_leads() -> tuple[list[dict], list[dict]]:
    """Return (100 valid unique leads, 3 problem rows). Deterministic: same output on every run."""
    valid: list[dict] = []
    for i in range(100):
        prefix = COMPANY_PREFIX[i % len(COMPANY_PREFIX)]
        suffix = COMPANY_SUFFIX[(i * 7 + i // len(COMPANY_PREFIX)) % len(COMPANY_SUFFIX)]
        company = f"{prefix} {suffix}"
        domain = f"{prefix.lower()}-{suffix.lower()}.example"
        first = FIRST_NAMES[(i * 3) % len(FIRST_NAMES)]
        last = LAST_NAMES[(i * 7) % len(LAST_NAMES)]
        slug = f"{first.lower()}.{last.lower()}"
        valid.append({
            "company_name": company,
            "company_website": f"https://www.{domain}",
            "industry": INDUSTRIES[(i * 5 + i // 10) % len(INDUSTRIES)],
            "company_size": SIZES[(i * 3) % len(SIZES)],
            "country": COUNTRIES[(i * 3 + i // 8) % len(COUNTRIES)],
            "contact_name": f"{first} {last}",
            "contact_email": f"{slug}@{domain}",
            "job_title": TITLES[(i * 7 + i // 10) % len(TITLES)],
            "linkedin_url": f"https://linkedin.com/in/{slug}-{i}" if i % 3 != 0 else "",
            "source": SOURCES[i % len(SOURCES)],
        })
    duplicate = dict(valid[4])
    duplicate["company_name"] = valid[4]["company_name"] + " Inc"
    problem_rows = [
        duplicate,  # duplicate inside the file (same email)
        {"company_name": "Broken Contact Co", "company_website": "brokenco.example", "contact_name": "Bad Email", "contact_email": "not-an-email"},
        {"company_name": "", "contact_email": "nobody@example.com", "contact_name": "No Company"},
    ]
    return valid, problem_rows


def to_csv(rows: list[dict]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c, "") for c in COLUMNS})
    return buffer.getvalue().encode("utf-8")


def wait_for_workflow(client: httpx.Client, headers: dict, wf_id: str, statuses: set[str], timeout: float = 180.0) -> dict:
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        res = client.get(f"{API}/workflows/{wf_id}", headers=headers)
        res.raise_for_status()
        last = res.json()
        if last["status"] in statuses:
            return last
        if last["status"] == "failed":
            raise AssertionError(f"Workflow failed: {last.get('error')}")
        time.sleep(0.5)
    raise AssertionError(f"Timed out waiting for workflow status {statuses}; last status was {last.get('status')}")


def check(condition: bool, label: str) -> None:
    print(f"  [{'PASS' if condition else 'FAIL'}] {label}")
    if not condition:
        raise AssertionError(label)


def main() -> int:
    DEMO_DIR.mkdir(exist_ok=True)
    print(f"LeadFlow demo against {BASE_URL}")
    client = httpx.Client(timeout=60.0)

    # Wait for API
    for _ in range(60):
        try:
            if client.get(f"{BASE_URL}/health/ready").status_code == 200:
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    else:
        print("API is not ready at", BASE_URL)
        return 1

    # 1. Account
    email = f"demo-{uuid.uuid4().hex[:8]}@leadflow.demo"
    password = "DemoPass123!"
    reg = client.post(f"{API}/auth/register", json={
        "email": email, "password": password, "full_name": "Demo Founder",
        "sender_name": "Alex Founder", "sender_title": "Founder", "sender_company": "LeadFlow Demo Co",
    })
    reg.raise_for_status()
    tokens = reg.json()["tokens"]
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    print(f"\nPhase 1 - Account\n  Registered {email}")

    # 2. Build CSV
    valid, problem_rows = build_leads()
    all_rows = valid + problem_rows
    csv_bytes = to_csv(all_rows)
    (DEMO_DIR / "demo_leads_100.csv").write_bytes(csv_bytes)
    print(f"\nPhase 2 - Synthetic dataset\n  100 valid leads + 1 duplicate + 2 invalid rows = {len(all_rows)} CSV rows ({len(csv_bytes)} bytes)")
    print("  Saved demo/demo_leads_100.csv")

    # 3. Upload
    upload = client.post(f"{API}/imports", headers=headers, files={"file": ("demo_leads_100.csv", csv_bytes, "text/csv")})
    upload.raise_for_status()
    payload = upload.json()
    job_id = payload["import_job"]["id"]
    wf_id = payload["workflow_execution_id"]
    print(f"\nPhase 3 - Upload and pipeline\n  Import job {job_id} accepted (HTTP {upload.status_code}), workflow {wf_id}")

    # 4. Workflow reaches approval gate
    wf = wait_for_workflow(client, headers, wf_id, {"waiting_approval"})
    steps = {s["name"]: s for s in wf["steps"]}
    job = client.get(f"{API}/imports/{job_id}", headers=headers).json()
    print("\nPhase 4 - Workflow stopped for human approval")
    print(f"  Import: total={job['total_rows']} valid={job['valid_rows']} invalid={job['invalid_rows']} duplicates={job['duplicate_rows']} created={job['created_rows']} updated={job['updated_rows']}")
    for name in ["validate_file", "clean_records", "detect_duplicates", "save_leads", "enrich_companies", "calculate_scores", "generate_email_drafts", "wait_for_approval"]:
        step = steps[name]
        print(f"  step {name:<24} status={step['status']:<10} attempts={step['attempt']} duration_ms={step['duration_ms']}")
    enrich = steps["enrich_companies"]
    check(job["total_rows"] == 103, "CSV had 103 data rows")
    check(job["invalid_rows"] == 2, "2 invalid rows were rejected and reported")
    check(job["duplicate_rows"] == 1, "1 duplicate row inside the file was removed")
    check(job["valid_rows"] == 100 and job["created_rows"] == 100, "100 valid leads were created")
    check(job["report"]["companies_created"] == 100, "100 companies were created")
    check(enrich["status"] == "succeeded" and enrich["attempt"] == 2, "enrichment succeeded on attempt 2 after a retry")
    check(any("timeout" in str(h.get("error", "")).lower() for h in (enrich["retry_history"] or [])), "retry history contains the simulated external API timeout")
    check(steps["wait_for_approval"]["status"] == "waiting", "workflow is paused at wait_for_approval")
    check(steps["wait_for_approval"]["output_metadata"]["pending"] == 100, "100 email drafts await human approval")
    check(wf["status"] == "waiting_approval", "workflow status is waiting_approval")

    # 5. Drafts and scores
    drafts = client.get(f"{API}/drafts?status=pending_approval&page_size=200", headers=headers).json()
    check(drafts["total"] == 100, "draft review queue has 100 pending drafts")
    leads = client.get(f"{API}/leads?page_size=200", headers=headers).json()
    check(leads["total"] == 100, "lead list has 100 leads")
    summary = client.get(f"{API}/analytics/summary", headers=headers).json()
    priorities = {p["label"]: p["count"] for p in summary["priority_distribution"]}
    print(f"\nPhase 5 - Enrichment, scoring and drafts")
    print(f"  Average score: {summary['average_score']} | priority mix: {priorities}")
    print(f"  Draft providers: {sorted({d['generation_method'] for d in drafts['items']})}")
    check(sum(priorities.values()) == 100, "all 100 leads have an explainable score")
    check(all(d["status"] == "pending_approval" for d in drafts["items"]), "no email is sent before approval")
    check(client.get(f"{API}/deliveries", headers=headers).json()["total"] == 0, "zero deliveries exist before approval")

    # Edit the first draft to show versioning, then approve everything in one action
    sample = drafts["items"][0]
    edited = client.patch(f"{API}/drafts/{sample['id']}", headers=headers, json={"subject": "Edited by demo reviewer"})
    edited.raise_for_status()
    check(edited.json()["version"] == 2 and edited.json()["status"] == "pending_approval", "editing a draft creates version 2 and keeps it pending")

    bulk = client.post(f"{API}/drafts/bulk-approve", headers=headers, json={"all_pending": True})
    bulk.raise_for_status()
    bulk_body = bulk.json()
    print(f"\nPhase 6 - Human approval\n  Bulk approved {bulk_body['approved']} drafts; pending remaining: {bulk_body['pending_remaining']}")
    check(bulk_body["approved"] == 100 and bulk_body["pending_remaining"] == 0, "all 100 drafts were approved")

    # 6. Workflow resumes and completes
    wf = wait_for_workflow(client, headers, wf_id, {"completed"}, timeout=180.0)
    steps = {s["name"]: s for s in wf["steps"]}
    print(f"\nPhase 7 - Resume, delivery and verification\n  Workflow status: {wf['status']} in {wf['duration_ms']} ms")
    print(f"  send_approved_emails: {steps['send_approved_emails']['output_metadata']}")
    # Delivery runs asynchronously through the outbox worker: wait until all 100 records are sent.
    deadline = time.time() + 120
    deliveries = client.get(f"{API}/deliveries?page_size=200", headers=headers).json()
    while time.time() < deadline and not (deliveries["total"] == 100 and all(d["status"] == "sent" for d in deliveries["items"])):
        time.sleep(0.3)
        deliveries = client.get(f"{API}/deliveries?page_size=200", headers=headers).json()
    print(f"  deliveries after worker finished: {deliveries['total']}")
    draft_final = client.get(f"{API}/drafts?status=sent&page_size=200", headers=headers).json()
    summary = client.get(f"{API}/analytics/summary", headers=headers).json()
    check(wf["status"] == "completed", "workflow completed after approval")
    check(summary["funnel"] == {"leads": 100, "enriched": 100, "scored": 100, "drafted": 100, "approved": 100, "sent": 100}, f"funnel is 100 at every stage: {summary['funnel']}")
    check(deliveries["total"] == 100 and all(d["status"] == "sent" for d in deliveries["items"]), "100 deliveries recorded with status sent")
    check(all((d["provider_message_id"] or "").startswith("mock-") for d in deliveries["items"]), "all deliveries used the mock email provider")
    check(draft_final["total"] == 100, "100 drafts are now in status sent")
    edited_final = client.get(f"{API}/drafts/{sample['id']}", headers=headers).json()
    check(edited_final["approved_version"] == 2 and edited_final["approved_subject"] == "Edited by demo reviewer", "the sent email used the approved version 2 snapshot")
    check(len(edited_final["deliveries"]) == 1, "exactly one delivery per approved draft (idempotent)")

    print("\nPhase 8 - Workflow timeline")
    for step in wf["steps"]:
        print(f"  {step['name']:<24} {step['status']:<10} attempts={step['attempt']} retries={len(step['retry_history'] or [])}")

    result = {
        "import_job_id": job_id,
        "workflow_id": wf_id,
        "funnel": summary["funnel"],
        "average_score": summary["average_score"],
        "priority_distribution": priorities,
        "enrichment_attempts": enrich["attempt"],
        "enrichment_retry_history": enrich["retry_history"],
        "workflow_status": wf["status"],
        "workflow_duration_ms": wf["duration_ms"],
    }
    (DEMO_DIR / "demo_run_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print("\nALL DEMO CHECKS PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as exc:
        print(f"\nDEMO CHECK FAILED: {exc}")
        sys.exit(1)
    except httpx.HTTPError as exc:
        print(f"\nHTTP ERROR: {exc}")
        sys.exit(1)
