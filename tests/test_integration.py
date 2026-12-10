"""Phase 4 end-to-end integration tests for SupplyGuard."""

from decimal import Decimal
import pytest
from fastapi.testclient import TestClient

from supplyguard.adapters.db import init_db
from supplyguard.adapters.erp_client import MockERPClient
from supplyguard.adapters.sample_loader import load_scenarios
from supplyguard.config import settings
from supplyguard.main import app
from supplyguard.orchestration.workflow import run_disruption_workflow
from supplyguard.schemas import IncidentStatus


@pytest.mark.asyncio
async def test_erp_client_recovers_from_503_and_timeout():
    """Verify MockERPClient retries and recovers from transient 503 and timeout errors."""
    client = MockERPClient(
        max_retries=3,
        base_backoff_seconds=0.01,
        simulate_503_count=1,
        simulate_timeout_count=1,
    )
    pos = await client.get_purchase_orders()
    assert len(pos) == 6
    assert client.attempts_made == 3  # 1 timeout + 1 503 + 1 success


@pytest.mark.asyncio
async def test_erp_client_fails_gracefully_after_exhausting_retries(tmp_path):
    """Verify workflow returns FAILED gracefully when ERP stays down after max retries."""
    db_file = str(tmp_path / "erp_fail.db")
    init_db(db_file)

    broken_erp = MockERPClient(max_retries=2, base_backoff_seconds=0.01, simulate_503_count=5)
    report = await run_disruption_workflow(
        idempotency_key="erp-down-01",
        disruption_text="Aster Components reports a 5-day delay for PO-2001.",
        use_llm=False,
        erp_client=broken_erp,
        db_path=db_file,
    )
    assert report.status == IncidentStatus.FAILED
    assert report.recommended_plan.strategy == "ERP_UNAVAILABLE"


def test_end_to_end_api_scenarios(tmp_path, monkeypatch):
    """Verify full FastAPI /ingest -> MitigationReport across key hackathon scenarios."""
    db_file = str(tmp_path / "e2e.db")
    monkeypatch.setattr(settings, "database_path", db_file)
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    init_db(db_file)

    scenarios = {s["scenario_id"]: s for s in load_scenarios()}

    with TestClient(app) as client:
        # 1. SC-02: Multi-source conflict -> authority 3 wins (7d delay), conflict_alert logged, PAUSED_HITL_REQUIRED
        sc02 = scenarios["SC-02"]
        r2 = client.post(
            "/api/v1/incidents/ingest",
            headers={"Idempotency-Key": "e2e-sc02"},
            json={
                "po_id": sc02["po_id"],
                "supplier_id": sc02["supplier_id"],
                "sources": sc02["sources"],
                "allow_split": False,
            },
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["status"] == "PAUSED_HITL_REQUIRED"
        assert d2["affected_pos"] == ["PO-2002"]
        assert len(d2["conflict_alerts"]) == 1
        assert d2["conflict_alerts"][0]["chosen_value"] == 7
        assert Decimal(d2["financial_breakdown"]["base_penalty"]) == Decimal("5850.00")
        assert len(d2["citations"]) >= 1
        assert d2["citations"][0]["doc_name"] == "MSA_BEACON_2026.pdf"

        # 2. SC-03: High exposure (INR 1,008,000 > 850,000) -> PAUSED_HITL_REQUIRED
        sc03 = scenarios["SC-03"]
        r3 = client.post(
            "/api/v1/incidents/ingest",
            headers={"Idempotency-Key": "e2e-sc03"},
            json={
                "po_id": sc03["po_id"],
                "supplier_id": sc03["supplier_id"],
                "sources": sc03["sources"],
            },
        )
        assert r3.status_code == 200
        d3 = r3.json()
        assert d3["status"] == "PAUSED_HITL_REQUIRED"
        assert Decimal(d3["financial_breakdown"]["base_penalty"]) == Decimal("1008000.00")
        assert Decimal(d3["financial_breakdown"]["total_exposure"]) > Decimal("850000.00")

        # 3. SC-05: 2-vendor split (PO-2001, 600 units of BAT-01) -> COMPLETED with 2 allocations
        sc05 = scenarios["SC-05"]
        r5 = client.post(
            "/api/v1/incidents/ingest",
            headers={"Idempotency-Key": "e2e-sc05"},
            json={
                "po_id": sc05["po_id"],
                "supplier_id": sc05["supplier_id"],
                "sources": sc05["sources"],
                "allow_split": True,
            },
        )
        assert r5.status_code == 200
        d5 = r5.json()
        assert d5["status"] == "COMPLETED"
        assert d5["recommended_plan"]["strategy"] == "RECOMMENDED"
        assert len(d5["recommended_plan"]["allocations"]) == 2
        assert sum(a["quantity"] for a in d5["recommended_plan"]["allocations"]) == 600
        assert Decimal(d5["financial_breakdown"]["base_penalty"]) == Decimal("6600.00")

        # 4. SC-08: Missing MSA (SUP-105) + single backup vendor (SUP-102) -> COMPLETED, penalty 0, backup 5000
        sc08 = scenarios["SC-08"]
        r8 = client.post(
            "/api/v1/incidents/ingest",
            headers={"Idempotency-Key": "e2e-sc08"},
            json={
                "po_id": sc08["po_id"],
                "supplier_id": sc08["supplier_id"],
                "sources": sc08["sources"],
            },
        )
        assert r8.status_code == 200
        d8 = r8.json()
        assert d8["status"] == "COMPLETED"
        assert d8["citations"] == []
        assert Decimal(d8["financial_breakdown"]["base_penalty"]) == Decimal("0.00")
        assert Decimal(d8["financial_breakdown"]["backup_cost"]) == Decimal("5000.00")
        assert d8["recommended_plan"]["allocations"][0]["vendor_id"] == "SUP-102"

        # 5. Multiple affected POs for SUP-101 via multipart upload
        r_multi = client.post(
            "/api/v1/incidents/ingest",
            headers={"Idempotency-Key": "e2e-multi"},
            data={"disruption_text": "Aster Components (SUP-101) factory shutdown causing 5-day delay."},
        )
        assert r_multi.status_code == 200
        d_multi = r_multi.json()
        assert set(d_multi["affected_pos"]) == {"PO-2001", "PO-2006"}

        # 6. List incidents endpoint
        listed = client.get("/api/v1/incidents")
        assert listed.status_code == 200
        assert len(listed.json()) == 5
