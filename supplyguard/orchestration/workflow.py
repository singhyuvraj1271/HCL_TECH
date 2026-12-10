"""End-to-end async SupplyGuard workflow orchestrator."""

from datetime import datetime, timezone
import time
import uuid
from decimal import Decimal
from typing import Any, Dict, List, Optional

from supplyguard.adapters.db import add_audit_log, get_incident, save_incident
from supplyguard.adapters.erp_client import MockERPClient
from supplyguard.schemas import (
    Citation,
    ConflictAlert,
    FinancialBreakdown,
    IncidentStatus,
    MitigationReport,
    PerformanceMetrics,
    RecommendedPlan,
    RejectedVendor,
    VendorAllocation,
)
from supplyguard.services.conflict_resolver import resolve_source_conflicts
from supplyguard.services.contract_analyzer import (
    evaluate_force_majeure,
    get_contract_for_supplier,
)
from supplyguard.services.disruption_analyzer import analyze_disruption, detect_embedded_sources
from supplyguard.services.document_parser import (
    extract_text_from_pdf_bytes,
    extract_text_from_raw_text,
)
from supplyguard.services.financial_calculator import calculate_financial_breakdown
from supplyguard.services.po_matcher import match_affected_pos
from supplyguard.services.risk_controller import evaluate_hitl_requirement
from supplyguard.services.supplier_recommender import recommend_backup_suppliers


async def run_disruption_workflow(
    *,
    idempotency_key: str,
    disruption_text: Optional[str] = None,
    pdf_bytes: Optional[bytes] = None,
    filename: str = "upload.pdf",
    orders_override: Optional[List[Dict[str, Any]]] = None,
    sources: Optional[List[Dict[str, Any]]] = None,
    po_id_hint: Optional[str] = None,
    supplier_id_hint: Optional[str] = None,
    force_majeure_claim: Optional[bool] = None,
    force_majeure_evidence: Optional[List[str]] = None,
    required_by_override: Optional[str] = None,
    allow_split: bool = True,
    confidence_override: Optional[float] = None,
    use_llm: bool = True,
    erp_client: Optional[MockERPClient] = None,
    db_path: Optional[str] = None,
) -> MitigationReport:
    """
    Execute the complete SupplyGuard disruption resolution pipeline:
      1. Extract & sanitize document text (PDF or text).
      2. Extract structured disruption signals via Claude (or fallback).
      3. Resolve multi-source conflicts (authority -> timestamp).
      4. Query Mock ERP (with retries) and match affected Purchase Orders.
      5. Retrieve grounded MSA contract terms & verbatim citations; verify force majeure.
      6. Recommend lowest-cost feasible backup supplier (or 2-vendor split).
      7. Calculate deterministic Decimal financial breakdown.
      8. Apply HITL risk & confidence gate (> ₹8,50,000 or < 0.85).
      9. Persist report + checkpoint state to SQLite.
    """
    start_time = time.perf_counter()
    incident_id = str(uuid.uuid4())
    client = erp_client or MockERPClient()

    # Step 1: Parse document text
    if pdf_bytes:
        parsed_doc = extract_text_from_pdf_bytes(pdf_bytes, filename=filename)
        combined_text = parsed_doc.full_text
    else:
        raw = disruption_text or ""
        if not raw and sources:
            raw = "\n".join(str(s.get("text", "")) for s in sources if s.get("text"))
        parsed_doc = extract_text_from_raw_text(raw, filename=filename)
        combined_text = parsed_doc.full_text

    # Step 2: Structured extraction (Claude Sonnet or offline fallback)
    extracted, usage = await analyze_disruption(combined_text, use_llm=use_llm)

    # Merge explicit payload hints (without inventing values)
    po_ids = list(extracted.po_ids)
    if po_id_hint and po_id_hint.upper() not in po_ids:
        po_ids.insert(0, po_id_hint.upper())

    supplier_id = (supplier_id_hint or extracted.supplier_id or "").upper() or None
    delay_days = extracted.delay_days if extracted.delay_days is not None else 0
    confidence = confidence_override if confidence_override is not None else extracted.confidence_score

    # Step 3: Multi-source conflict resolution (explicit sources OR conflicting signals inside a single PDF)
    conflict_alerts: List[ConflictAlert] = []
    winning_source: Dict[str, Any] = {}
    effective_sources = sources if sources else detect_embedded_sources(combined_text)
    if effective_sources:
        winning_source, conflict_alerts, adjusted_conf = resolve_source_conflicts(
            effective_sources, base_confidence=confidence
        )
        if winning_source.get("delay_days") is not None:
            delay_days = int(winning_source["delay_days"])
        if confidence_override is None:
            confidence = adjusted_conf

    # Handle completely invalid / unparseable notice explicitly
    if not combined_text.strip() and not po_ids and not supplier_id:
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        report = MitigationReport(
            incident_id=incident_id,
            status=IncidentStatus.FAILED,
            confidence_score=0.0,
            affected_pos=[],
            financial_breakdown=FinancialBreakdown(
                breakdown_notes="Invalid or empty disruption notice; no supplier or PO identified."
            ),
            recommended_plan=RecommendedPlan(
                strategy="NO_ACTION",
                reasoning="Cannot analyze an empty or invalid disruption notice.",
            ),
            metrics=PerformanceMetrics(
                latency_ms=latency_ms,
                total_tokens=usage.total_tokens,
                estimated_cost_usd=usage.estimated_cost_usd,
            ),
        )
        save_incident(
            incident_id=incident_id,
            status=report.status.value,
            report=report.model_dump(mode="json"),
            idempotency_key=idempotency_key,
            db_path=db_path,
        )
        add_audit_log(incident_id, "FAILED", "system", "Invalid or empty notice", db_path=db_path)
        return report

    # Step 4: Query Mock ERP with retry protection & match affected POs
    try:
        all_pos = await client.get_purchase_orders(override_orders=orders_override)
        suppliers = await client.get_suppliers()
        inventory_map = await client.get_inventory_map()
    except RuntimeError as erp_err:
        latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
        report = MitigationReport(
            incident_id=incident_id,
            status=IncidentStatus.FAILED,
            confidence_score=round(confidence, 2),
            affected_pos=po_ids,
            financial_breakdown=FinancialBreakdown(breakdown_notes=str(erp_err)),
            recommended_plan=RecommendedPlan(
                strategy="ERP_UNAVAILABLE",
                reasoning=f"Unable to fetch ERP inventory/vendor data after retries: {erp_err}",
            ),
            conflict_alerts=conflict_alerts,
            metrics=PerformanceMetrics(
                latency_ms=latency_ms,
                total_tokens=usage.total_tokens,
                estimated_cost_usd=usage.estimated_cost_usd,
            ),
        )
        save_incident(
            incident_id=incident_id,
            status=report.status.value,
            report=report.model_dump(mode="json"),
            idempotency_key=idempotency_key,
            db_path=db_path,
        )
        add_audit_log(incident_id, "FAILED", "system", str(erp_err), db_path=db_path)
        return report

    affected_pos = match_affected_pos(
        purchase_orders=all_pos,
        po_ids=po_ids if po_ids else None,
        supplier_id=supplier_id,
        product_ids=extracted.product_ids if extracted.product_ids else None,
    )
    affected_po_ids = [str(po["po_id"]) for po in affected_pos]

    # Resolve primary supplier from matched PO if not explicitly found in text
    if not supplier_id and affected_pos:
        supplier_id = str(affected_pos[0].get("supplier_id", "")).upper() or None

    # Step 5: Contract grounding & force-majeure verification
    contract = get_contract_for_supplier(supplier_id) if supplier_id else None
    citations: List[Citation] = list(contract.citations) if contract else []

    fm_claimed = (
        force_majeure_claim
        if force_majeure_claim is not None
        else extracted.force_majeure_claimed
    )
    fm_evidence = list(force_majeure_evidence or [])
    if not fm_evidence and extracted.force_majeure_evidence_provided:
        fm_evidence = ["Documentary evidence cited in disruption notice"]
    fm_accepted, fm_note = evaluate_force_majeure(fm_claimed, fm_evidence, contract)

    # Step 6: Backup supplier recommendation (single vendor or 2-vendor split)
    all_allocations: List[VendorAllocation] = []
    all_rejected: List[RejectedVendor] = []
    plan_reasons: List[str] = []
    total_backup_cost = Decimal("0.00")
    any_recommended = False
    all_meet_deadline = bool(affected_pos)
    max_eta: Optional[int] = None

    for po in affected_pos:
        plan = recommend_backup_suppliers(
            po=po,
            suppliers=suppliers,
            inventory_map=inventory_map,
            required_by_override=required_by_override,
            allow_split=allow_split,
        )
        if plan.strategy == "RECOMMENDED":
            any_recommended = True
            total_backup_cost += plan.extra_cost
            all_allocations.extend(plan.allocations)
            if plan.estimated_arrival_days is not None:
                max_eta = (
                    plan.estimated_arrival_days
                    if max_eta is None
                    else max(max_eta, plan.estimated_arrival_days)
                )
        else:
            all_meet_deadline = False
        plan_reasons.append(f"{po['po_id']}: {plan.reasoning}")
        all_rejected.extend(plan.rejected_vendors)

    if not affected_pos:
        recommended_plan = RecommendedPlan(
            strategy="NO_AFFECTED_POS",
            reasoning="No open purchase orders matched the disruption notice.",
        )
    else:
        # Deduplicate rejected vendors by (vendor_id, reason) while preserving order
        seen_rej = set()
        unique_rejected: List[RejectedVendor] = []
        for rv in all_rejected:
            key = (rv.vendor_id, rv.reason)
            if key not in seen_rej:
                seen_rej.add(key)
                unique_rejected.append(rv)

        recommended_plan = RecommendedPlan(
            strategy="RECOMMENDED" if any_recommended else "NO_FEASIBLE_SUPPLIER",
            allocations=all_allocations,
            extra_cost=total_backup_cost,
            estimated_arrival_days=max_eta,
            meets_deadline=all_meet_deadline and any_recommended,
            reasoning=" | ".join(plan_reasons),
            rejected_vendors=unique_rejected,
        )

    # Step 7: Deterministic Decimal financial calculation
    financial_breakdown = calculate_financial_breakdown(
        affected_pos=affected_pos,
        delay_days=delay_days,
        contract=contract,
        backup_cost=total_backup_cost,
        force_majeure_accepted=fm_accepted,
    )
    if fm_claimed:
        financial_breakdown.breakdown_notes = f"{financial_breakdown.breakdown_notes} | {fm_note}"

    # Lower confidence if no affected POs were found for a disruption notice
    if not affected_pos and confidence_override is None:
        confidence = min(confidence, 0.60)

    # Step 8: HITL risk & confidence gate
    status, hitl_reasons = evaluate_hitl_requirement(
        total_exposure=financial_breakdown.total_exposure,
        confidence_score=confidence,
    )

    latency_ms = round((time.perf_counter() - start_time) * 1000, 2)
    report = MitigationReport(
        incident_id=incident_id,
        status=status,
        confidence_score=round(confidence, 2),
        affected_pos=affected_po_ids,
        financial_breakdown=financial_breakdown,
        recommended_plan=recommended_plan,
        citations=citations,
        conflict_alerts=conflict_alerts,
        metrics=PerformanceMetrics(
            latency_ms=latency_ms,
            total_tokens=usage.total_tokens,
            estimated_cost_usd=usage.estimated_cost_usd,
        ),
    )

    # Step 9: Persist full report and HITL checkpoint state (so approval never re-runs LLM)
    saved_state = {
        "extracted": extracted.model_dump(mode="json"),
        "winning_source": winning_source,
        "delay_days": delay_days,
        "supplier_id": supplier_id,
        "force_majeure_accepted": fm_accepted,
        "hitl_reasons": hitl_reasons,
        "injection_detected": parsed_doc.injection_detected,
        "flagged_patterns": parsed_doc.flagged_patterns,
        "llm_extraction_completed": True,
    }
    save_incident(
        incident_id=incident_id,
        status=report.status.value,
        report=report.model_dump(mode="json"),
        idempotency_key=idempotency_key,
        saved_state=saved_state,
        db_path=db_path,
    )
    add_audit_log(
        incident_id=incident_id,
        action=f"INGESTED_{report.status.value}",
        actor="system",
        notes="; ".join(hitl_reasons),
        db_path=db_path,
    )
    return report


def resume_approved_incident(
    incident_id: str,
    approver: str = "ops_manager",
    notes: str = "",
    db_path: Optional[str] = None,
) -> MitigationReport:
    """
    Resume and finalize a paused incident directly from persisted SQLite state.
    Guarantees zero re-execution of earlier LLM extraction calls.
    """
    record = get_incident(incident_id, db_path=db_path)
    if not record:
        raise KeyError(f"Incident '{incident_id}' not found.")

    if record["status"] != IncidentStatus.PAUSED_HITL_REQUIRED.value:
        raise ValueError(
            f"Incident '{incident_id}' cannot be approved from status '{record['status']}'."
        )

    report = MitigationReport(**record["report"])
    report.status = IncidentStatus.COMPLETED

    saved_state = dict(record.get("saved_state") or {})
    saved_state["hitl_decision"] = "APPROVED"
    saved_state["approved_by"] = approver
    saved_state["approved_at"] = datetime.now(timezone.utc).isoformat()
    saved_state["approval_notes"] = notes

    save_incident(
        incident_id=incident_id,
        status=report.status.value,
        report=report.model_dump(mode="json"),
        saved_state=saved_state,
        db_path=db_path,
    )
    add_audit_log(
        incident_id=incident_id,
        action="APPROVED",
        actor=approver,
        notes=notes or "Approved by human reviewer; resumed from saved state.",
        db_path=db_path,
    )
    return report


def reject_paused_incident(
    incident_id: str,
    approver: str = "ops_manager",
    notes: str = "",
    db_path: Optional[str] = None,
) -> MitigationReport:
    """
    Reject a paused incident directly from persisted SQLite state.
    Transitions status to FAILED and logs the rejection audit trail.
    """
    record = get_incident(incident_id, db_path=db_path)
    if not record:
        raise KeyError(f"Incident '{incident_id}' not found.")

    if record["status"] != IncidentStatus.PAUSED_HITL_REQUIRED.value:
        raise ValueError(
            f"Incident '{incident_id}' cannot be rejected from status '{record['status']}'."
        )

    report = MitigationReport(**record["report"])
    report.status = IncidentStatus.FAILED
    reason_text = notes or "Rejected by human reviewer."
    report.recommended_plan.reasoning = (
        f"{report.recommended_plan.reasoning} | [HUMAN REJECTED by {approver}: {reason_text}]"
    ).strip(" |")

    saved_state = dict(record.get("saved_state") or {})
    saved_state["hitl_decision"] = "REJECTED"
    saved_state["rejected_by"] = approver
    saved_state["rejected_at"] = datetime.now(timezone.utc).isoformat()
    saved_state["rejection_notes"] = reason_text

    save_incident(
        incident_id=incident_id,
        status=report.status.value,
        report=report.model_dump(mode="json"),
        saved_state=saved_state,
        db_path=db_path,
    )
    add_audit_log(
        incident_id=incident_id,
        action="REJECTED",
        actor=approver,
        notes=reason_text,
        db_path=db_path,
    )
    return report
