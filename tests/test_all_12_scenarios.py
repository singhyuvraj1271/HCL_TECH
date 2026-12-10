"""Phase 7 comprehensive test suite covering all 12 mandatory hackathon test scenarios."""

from decimal import Decimal
import pytest
from fastapi.testclient import TestClient

from supplyguard.adapters.db import init_db
from supplyguard.adapters.sample_loader import load_scenarios
from supplyguard.config import settings
from supplyguard.evals.run_eval import run_evaluation
from supplyguard.main import app


@pytest.fixture
def api_client(tmp_path, monkeypatch):
    db_file = str(tmp_path / "all_12_scenarios.db")
    monkeypatch.setattr(settings, "database_path", db_file)
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    init_db(db_file)
    with TestClient(app) as client:
        yield client


def test_01_normal_supplier_disruption(api_client):
    """1. Normal supplier disruption (SC-01)."""
    resp = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-01"},
        json={
            "po_id": "PO-2001",
            "supplier_id": "SUP-101",
            "disruption_text": "Aster Components reports a five-day dispatch delay for BAT-01. PO-2001.",
            "allow_split": False,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "COMPLETED"
    assert body["affected_pos"] == ["PO-2001"]
    assert Decimal(body["financial_breakdown"]["base_penalty"]) == Decimal("9900.00")


def test_02_multiple_affected_purchase_orders(api_client):
    """2. Multiple affected purchase orders for SUP-101 (PO-2001 + PO-2006)."""
    resp = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-02"},
        data={"disruption_text": "Aster Components (SUP-101) reports a 5-day factory halt."},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert set(body["affected_pos"]) == {"PO-2001", "PO-2006"}


def test_03_missing_supplier_information(api_client):
    """3. Missing supplier information -> low confidence + NO_AFFECTED_POS + PAUSED_HITL_REQUIRED."""
    resp = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-03"},
        data={"disruption_text": "Weather delay reported at regional warehouse for 4 days."},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["affected_pos"] == []
    assert body["recommended_plan"]["strategy"] == "NO_AFFECTED_POS"
    assert body["status"] == "PAUSED_HITL_REQUIRED"


def test_04_invalid_disruption_notice(api_client):
    """4. Invalid/empty disruption notice rejected cleanly with HTTP 400."""
    resp = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-04"},
        json={},
    )
    assert resp.status_code == 400


def test_05_missing_contract(api_client):
    """5. Missing contract (SUP-105 has no MSA) -> zero fabricated citations, INR 0.00 penalty."""
    resp = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-05"},
        json={
            "po_id": "PO-2005",
            "supplier_id": "SUP-105",
            "disruption_text": "Evergreen Cables reports a 3-day delay on PO-2005.",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["citations"] == []
    assert Decimal(body["financial_breakdown"]["base_penalty"]) == Decimal("0.00")
    assert body["recommended_plan"]["allocations"][0]["vendor_id"] == "SUP-102"


def test_06_conflicting_sources(api_client):
    """6. Conflicting disruption information (SC-02) -> authoritative port notice wins, conflict logged."""
    sc02 = {s["scenario_id"]: s for s in load_scenarios()}["SC-02"]
    resp = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-06"},
        json={
            "po_id": sc02["po_id"],
            "supplier_id": sc02["supplier_id"],
            "sources": sc02["sources"],
            "allow_split": False,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["conflict_alerts"]) == 1
    assert body["conflict_alerts"][0]["chosen_value"] == 7
    assert body["status"] == "PAUSED_HITL_REQUIRED"


def test_07_insufficient_single_vendor_stock_triggers_split(api_client):
    """7. Insufficient single-vendor stock -> 2-vendor split (SC-05)."""
    resp = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-07"},
        json={
            "po_id": "PO-2001",
            "supplier_id": "SUP-101",
            "disruption_text": "Aster confirms a 4-day delay on PO-2001.",
            "allow_split": True,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["recommended_plan"]["strategy"] == "RECOMMENDED"
    assert len(body["recommended_plan"]["allocations"]) == 2
    assert sum(a["quantity"] for a in body["recommended_plan"]["allocations"]) == 600


def test_08_no_feasible_alternative_supplier(api_client):
    """8. No feasible alternative supplier before tight deadline (SC-07)."""
    resp = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-08"},
        json={
            "po_id": "PO-2004",
            "supplier_id": "SUP-104",
            "disruption_text": "Delta reports a 10-day delay on PO-2004.",
            "required_by_override": "2026-12-12",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["recommended_plan"]["strategy"] == "NO_FEASIBLE_SUPPLIER"
    assert body["recommended_plan"]["allocations"] == []
    assert len(body["recommended_plan"]["rejected_vendors"]) >= 1


def test_09_high_financial_exposure_requires_approval(api_client):
    """9. High financial exposure (> INR 8,50,000) triggers PAUSED_HITL_REQUIRED (SC-03)."""
    resp = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-09"},
        json={
            "po_id": "PO-2004",
            "supplier_id": "SUP-104",
            "disruption_text": "Delta Power confirms a 30-day production delay on PO-2004.",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert Decimal(body["financial_breakdown"]["total_exposure"]) == Decimal("1008000.00")
    assert body["status"] == "PAUSED_HITL_REQUIRED"


def test_10_low_confidence_requires_review(api_client):
    """10. Low confidence (< 0.85) triggers PAUSED_HITL_REQUIRED (SC-04)."""
    resp = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-10"},
        json={
            "po_id": "PO-2003",
            "supplier_id": "SUP-103",
            "disruption_text": "Unverified forwarded message suggests a 6-day delay on PO-2003.",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["confidence_score"] < 0.85
    assert body["status"] == "PAUSED_HITL_REQUIRED"


def test_11_approval_and_workflow_resumption(api_client):
    """11. Approval resumes paused incident cleanly to COMPLETED."""
    r = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-11"},
        json={
            "po_id": "PO-2004",
            "supplier_id": "SUP-104",
            "disruption_text": "Delta Power confirms a 30-day delay on PO-2004.",
        },
    )
    inc_id = r.json()["incident_id"]
    assert r.json()["status"] == "PAUSED_HITL_REQUIRED"

    approved = api_client.post(
        f"/api/v1/incidents/{inc_id}/approve",
        headers={"X-API-Key": settings.supplyguard_api_key},
        json={"approver": "pankaj", "notes": "Verified with plant head"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "COMPLETED"


def test_12_rejected_approval(api_client):
    """12. Rejected approval transitions paused incident cleanly to FAILED."""
    r = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-12"},
        json={
            "po_id": "PO-2003",
            "supplier_id": "SUP-103",
            "disruption_text": "Unverified forwarded message suggests a 6-day delay on PO-2003.",
        },
    )
    inc_id = r.json()["incident_id"]
    assert r.json()["status"] == "PAUSED_HITL_REQUIRED"

    rejected = api_client.post(
        f"/api/v1/incidents/{inc_id}/reject",
        headers={"X-API-Key": settings.supplyguard_api_key},
        json={"approver": "rahul", "notes": "Rejecting unverified alert"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "FAILED"


@pytest.mark.asyncio
async def test_official_eval_harness_passes_all_8_scenarios():
    """Verify the official 8-scenario evaluation harness achieves 100% citation & extraction match."""
    results = await run_evaluation(use_llm=False)
    assert results["citation_accuracy_pct"] == 100.0
    assert results["extraction_f1"] == 1.0
    assert all(row["passed"] for row in results["scenarios"])


def test_port_2026_8841_pdf_calendar_days_and_embedded_conflict(api_client):
    """Regression test for PORT-2026-8841 (PO-2006): 6 Calendar Days vs 2-day prior email."""
    notice_text = (
        "OFFICIAL PORT AUTHORITY & LOGISTICS DISRUPTION NOTICE\n"
        "Reference: PO-2006 | Supplier: Aster Components (SUP-101) | Product: PCB-01\n"
        "Declared Delay: 6 Calendar Days\n"
        "1. Official Port Closure Notice (Authority 3 - 10:30 AM IST): "
        "PO-2006 (200 units of PCB-01) are delayed by exactly 6 calendar days.\n"
        "2. Prior Supplier Email Log (Authority 2 - 08:15 AM IST): "
        "Earlier today Aster Components sent a preliminary email estimating only a 2-day dispatch delay. "
        "That estimate is superseded by this official port authority bulletin.\n"
        "3. Contract & Mitigation Notes: MSA_ASTER_2026.pdf (§ 8.2: 2-day grace period, 0.50%/day penalty, 10% cap). "
        "No force-majeure claim has been filed."
    )
    resp = api_client.post(
        "/api/v1/incidents/ingest",
        headers={"Idempotency-Key": "tc-port-2026-8841"},
        data={"disruption_text": notice_text},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["affected_pos"] == ["PO-2006"]
    assert body["financial_breakdown"]["billable_delay_days"] == 4
    assert Decimal(body["financial_breakdown"]["base_penalty"]) == Decimal("3120.00")
    assert Decimal(body["financial_breakdown"]["backup_cost"]) == Decimal("3000.00")
    assert Decimal(body["financial_breakdown"]["total_exposure"]) == Decimal("6120.00")
    assert len(body["conflict_alerts"]) == 1
    assert body["conflict_alerts"][0]["chosen_value"] == 6
    assert body["confidence_score"] == 0.77
    assert body["status"] == "PAUSED_HITL_REQUIRED"
