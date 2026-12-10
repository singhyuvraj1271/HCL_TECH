"""Incident ingestion, lookup, listing, and HITL approval routers."""

import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException, Request

from supplyguard.adapters.db import (
    get_audit_logs,
    get_incident,
    get_incident_by_idempotency_key,
    list_incidents,
)
from supplyguard.config import settings
from supplyguard.orchestration.workflow import (
    reject_paused_incident,
    resume_approved_incident,
    run_disruption_workflow,
)
from supplyguard.schemas import ApprovalRequest, IncidentStatus, MitigationReport

router = APIRouter(prefix="/api/v1/incidents", tags=["Incidents"])


def _verify_api_key(x_api_key: Optional[str]) -> None:
    """Validate X-API-Key header for HITL approval/rejection endpoints."""
    if not x_api_key or x_api_key != settings.supplyguard_api_key:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key header.")


def _parse_json_field(raw: Any, field_name: str) -> Any:
    """Safely decode a JSON string field from multipart form data."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid JSON in '{field_name}': {exc}") from exc


@router.post("/ingest", response_model=MitigationReport)
async def ingest_incident(
    request: Request,
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
) -> MitigationReport:
    """
    Ingest a disruption notice (PDF/text + optional orders JSON / multi-source payload).
    Supports both `multipart/form-data` (file uploads) and `application/json`.
    Enforces `Idempotency-Key` deduplication.
    """
    existing = get_incident_by_idempotency_key(idempotency_key)
    if existing:
        return MitigationReport(**existing["report"])

    content_type = request.headers.get("content-type", "").lower()

    disruption_text: Optional[str] = None
    pdf_bytes: Optional[bytes] = None
    filename = "inline_notice.txt"
    orders_override: Optional[List[Dict[str, Any]]] = None
    sources: Optional[List[Dict[str, Any]]] = None
    po_id_hint: Optional[str] = None
    supplier_id_hint: Optional[str] = None
    force_majeure_claim: Optional[bool] = None
    force_majeure_evidence: Optional[List[str]] = None
    required_by_override: Optional[str] = None
    allow_split: bool = True

    if "application/json" in content_type:
        body = await request.json()
        disruption_text = body.get("disruption_text") or body.get("notice_text")
        orders_override = body.get("orders_json") or body.get("purchase_orders")
        sources = body.get("sources")
        po_id_hint = body.get("po_id")
        supplier_id_hint = body.get("supplier_id")
        force_majeure_claim = body.get("force_majeure_claim")
        force_majeure_evidence = body.get("force_majeure_evidence")
        required_by_override = body.get("required_by_override")
        if "allow_split" in body:
            allow_split = bool(body["allow_split"])
    else:
        form = await request.form()
        disruption_text = form.get("disruption_text") or None
        po_id_hint = form.get("po_id") or None
        supplier_id_hint = form.get("supplier_id") or None
        required_by_override = form.get("required_by_override") or None
        orders_override = _parse_json_field(form.get("orders_json"), "orders_json")
        sources = _parse_json_field(form.get("sources"), "sources")
        fm_raw = form.get("force_majeure_claim")
        if fm_raw is not None and str(fm_raw).strip() != "":
            force_majeure_claim = str(fm_raw).lower() in {"true", "1", "yes"}
        force_majeure_evidence = _parse_json_field(
            form.get("force_majeure_evidence"), "force_majeure_evidence"
        )
        allow_split_raw = form.get("allow_split")
        if allow_split_raw is not None and str(allow_split_raw).strip() != "":
            allow_split = str(allow_split_raw).lower() in {"true", "1", "yes"}

        upload = form.get("file")
        if upload is not None and hasattr(upload, "read"):
            raw_bytes = await upload.read()
            upload_name = getattr(upload, "filename", "upload.txt") or "upload.txt"
            filename = upload_name
            if upload_name.lower().endswith(".pdf"):
                pdf_bytes = raw_bytes
            else:
                file_text = raw_bytes.decode("utf-8", errors="replace").strip()
                disruption_text = f"{disruption_text}\n{file_text}".strip() if disruption_text else file_text

    if not disruption_text and not pdf_bytes and not sources:
        raise HTTPException(
            status_code=400,
            detail="Provide 'disruption_text', an uploaded 'file' (PDF/TXT), or 'sources'.",
        )

    return await run_disruption_workflow(
        idempotency_key=idempotency_key,
        disruption_text=disruption_text,
        pdf_bytes=pdf_bytes,
        filename=filename,
        orders_override=orders_override,
        sources=sources,
        po_id_hint=po_id_hint,
        supplier_id_hint=supplier_id_hint,
        force_majeure_claim=force_majeure_claim,
        force_majeure_evidence=force_majeure_evidence,
        required_by_override=required_by_override,
        allow_split=allow_split,
    )


@router.get("", response_model=List[MitigationReport])
async def get_all_incidents(limit: int = 50) -> List[MitigationReport]:
    """List recent incidents stored in SQLite."""
    rows = list_incidents(limit=limit)
    return [MitigationReport(**row["report"]) for row in rows]


@router.get("/{incident_id}", response_model=MitigationReport)
async def fetch_incident(incident_id: str) -> MitigationReport:
    """Fetch stored MitigationReport and status for a given incident_id."""
    record = get_incident(incident_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
    return MitigationReport(**record["report"])


@router.get("/{incident_id}/audit")
async def fetch_incident_audit(incident_id: str) -> Dict[str, Any]:
    """Fetch saved HITL checkpoint state and chronological audit log for an incident."""
    record = get_incident(incident_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Incident '{incident_id}' not found.")
    return {
        "incident_id": incident_id,
        "status": record["status"],
        "saved_state": record["saved_state"],
        "audit_logs": get_audit_logs(incident_id),
    }


@router.post("/{incident_id}/approve", response_model=MitigationReport)
async def approve_incident(
    incident_id: str,
    payload: Optional[ApprovalRequest] = None,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> MitigationReport:
    """Approve a paused incident from saved SQLite state without re-running LLM extraction."""
    _verify_api_key(x_api_key)
    actor = payload.approver if payload else "ops_manager"
    notes = payload.notes if payload else ""
    try:
        return resume_approved_incident(incident_id=incident_id, approver=actor, notes=notes)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{incident_id}/reject", response_model=MitigationReport)
async def reject_incident(
    incident_id: str,
    payload: Optional[ApprovalRequest] = None,
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> MitigationReport:
    """Reject a paused incident (protected by X-API-Key)."""
    _verify_api_key(x_api_key)
    actor = payload.approver if payload else "ops_manager"
    notes = payload.notes if payload else "Rejected by human reviewer."
    try:
        return reject_paused_incident(incident_id=incident_id, approver=actor, notes=notes)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
