"""Phase 2 foundation smoke tests."""

from fastapi.testclient import TestClient

from supplyguard.adapters.db import init_db
from supplyguard.config import settings
from supplyguard.main import app


def test_health_and_foundation_flow(tmp_path, monkeypatch):
    """Verify /health, /ingest idempotency, GET incident, and /approve auth."""
    db_file = str(tmp_path / "test_supplyguard.db")
    monkeypatch.setattr(settings, "database_path", db_file)
    init_db(db_file)

    with TestClient(app) as client:
        # 1. Health check
        health = client.get("/health")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert body["database"] == "ready"
        assert body["contracts_loaded"] >= 1
        assert body["erp_vendors_loaded"] >= 1

        # 2. Ingest with Idempotency-Key
        resp1 = client.post(
            "/api/v1/incidents/ingest",
            headers={"Idempotency-Key": "idem-test-001"},
            data={"disruption_text": "Port closure at Chennai causing 5-day delay."},
        )
        assert resp1.status_code == 200
        data1 = resp1.json()
        assert data1["status"] == "PAUSED_HITL_REQUIRED"
        incident_id = data1["incident_id"]

        # 3. Duplicate Idempotency-Key returns same incident_id
        resp2 = client.post(
            "/api/v1/incidents/ingest",
            headers={"Idempotency-Key": "idem-test-001"},
            data={"disruption_text": "Port closure at Chennai causing 5-day delay."},
        )
        assert resp2.status_code == 200
        assert resp2.json()["incident_id"] == incident_id

        # 4. Fetch incident
        fetched = client.get(f"/api/v1/incidents/{incident_id}")
        assert fetched.status_code == 200
        assert fetched.json()["incident_id"] == incident_id

        # 5. Approve without X-API-Key fails with 401
        unauth = client.post(f"/api/v1/incidents/{incident_id}/approve")
        assert unauth.status_code == 401

        # 6. Approve with valid X-API-Key transitions to COMPLETED
        approved = client.post(
            f"/api/v1/incidents/{incident_id}/approve",
            headers={"X-API-Key": settings.supplyguard_api_key},
            json={"approver": "rahul", "notes": "Verified foundation"},
        )
        assert approved.status_code == 200
        assert approved.json()["status"] == "COMPLETED"

        # 7. Duplicate approval returns 409 Conflict
        dup_approve = client.post(
            f"/api/v1/incidents/{incident_id}/approve",
            headers={"X-API-Key": settings.supplyguard_api_key},
        )
        assert dup_approve.status_code == 409
