"""Phase 5 HITL approval, rejection, audit log, and zero-LLM-rerun tests."""

from fastapi.testclient import TestClient

from supplyguard.adapters.db import init_db
from supplyguard.adapters.sample_loader import load_scenarios
from supplyguard.config import settings
from supplyguard.main import app
import supplyguard.orchestration.workflow as workflow_module


def test_hitl_approve_resumes_without_rerunning_llm(tmp_path, monkeypatch):
    """Verify HITL approval resumes directly from SQLite without re-invoking analyze_disruption."""
    db_file = str(tmp_path / "hitl_approve.db")
    monkeypatch.setattr(settings, "database_path", db_file)
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    init_db(db_file)

    sc03 = {s["scenario_id"]: s for s in load_scenarios()}["SC-03"]

    with TestClient(app) as client:
        # 1. Ingest high-exposure incident -> PAUSED_HITL_REQUIRED
        ingest_resp = client.post(
            "/api/v1/incidents/ingest",
            headers={"Idempotency-Key": "hitl-sc03-approve"},
            json={
                "po_id": sc03["po_id"],
                "supplier_id": sc03["supplier_id"],
                "sources": sc03["sources"],
            },
        )
        assert ingest_resp.status_code == 200
        incident_id = ingest_resp.json()["incident_id"]
        assert ingest_resp.json()["status"] == "PAUSED_HITL_REQUIRED"

        # 2. Poison analyze_disruption to PROVE approval never calls LLM extraction again
        async def _forbid_llm(*args, **kwargs):
            raise AssertionError("LLM extraction MUST NOT be re-run on HITL approval!")

        monkeypatch.setattr(workflow_module, "analyze_disruption", _forbid_llm)

        # 3. Approve with valid X-API-Key
        approve_resp = client.post(
            f"/api/v1/incidents/{incident_id}/approve",
            headers={"X-API-Key": settings.supplyguard_api_key},
            json={"approver": "yuvraj", "notes": "Approved high-exposure mitigation"},
        )
        assert approve_resp.status_code == 200
        assert approve_resp.json()["status"] == "COMPLETED"
        assert approve_resp.json()["financial_breakdown"]["base_penalty"] == "1008000.00"

        # 4. Verify audit trail and persisted saved_state
        audit_resp = client.get(f"/api/v1/incidents/{incident_id}/audit")
        assert audit_resp.status_code == 200
        audit_data = audit_resp.json()
        assert audit_data["status"] == "COMPLETED"
        assert audit_data["saved_state"]["hitl_decision"] == "APPROVED"
        assert audit_data["saved_state"]["approved_by"] == "yuvraj"
        actions = [entry["action"] for entry in audit_data["audit_logs"]]
        assert actions == ["INGESTED_PAUSED_HITL_REQUIRED", "APPROVED"]

        # 5. Duplicate approval is blocked with 409 Conflict
        dup = client.post(
            f"/api/v1/incidents/{incident_id}/approve",
            headers={"X-API-Key": settings.supplyguard_api_key},
        )
        assert dup.status_code == 409


def test_hitl_reject_and_block_subsequent_approve(tmp_path, monkeypatch):
    """Verify HITL rejection transitions to FAILED, logs audit trail, and prevents later approval."""
    db_file = str(tmp_path / "hitl_reject.db")
    monkeypatch.setattr(settings, "database_path", db_file)
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    init_db(db_file)

    sc04 = {s["scenario_id"]: s for s in load_scenarios()}["SC-04"]

    with TestClient(app) as client:
        # 1. Ingest low-confidence scenario -> PAUSED_HITL_REQUIRED
        ingest_resp = client.post(
            "/api/v1/incidents/ingest",
            headers={"Idempotency-Key": "hitl-sc04-reject"},
            json={
                "po_id": sc04["po_id"],
                "supplier_id": sc04["supplier_id"],
                "sources": sc04["sources"],
            },
        )
        assert ingest_resp.status_code == 200
        incident_id = ingest_resp.json()["incident_id"]
        assert ingest_resp.json()["status"] == "PAUSED_HITL_REQUIRED"

        # 2. Missing API key fails with 401
        unauth = client.post(f"/api/v1/incidents/{incident_id}/reject")
        assert unauth.status_code == 401

        # 3. Reject with valid X-API-Key
        reject_resp = client.post(
            f"/api/v1/incidents/{incident_id}/reject",
            headers={"X-API-Key": settings.supplyguard_api_key},
            json={"approver": "amanraj", "notes": "Unverified source needs confirmation"},
        )
        assert reject_resp.status_code == 200
        body = reject_resp.json()
        assert body["status"] == "FAILED"
        assert "HUMAN REJECTED" in body["recommended_plan"]["reasoning"]

        # 4. Subsequent approval is blocked with 409
        later_approve = client.post(
            f"/api/v1/incidents/{incident_id}/approve",
            headers={"X-API-Key": settings.supplyguard_api_key},
        )
        assert later_approve.status_code == 409

        # 5. Audit log records ingestion + rejection
        audit_resp = client.get(f"/api/v1/incidents/{incident_id}/audit")
        assert audit_resp.status_code == 200
        actions = [entry["action"] for entry in audit_resp.json()["audit_logs"]]
        assert actions == ["INGESTED_PAUSED_HITL_REQUIRED", "REJECTED"]
