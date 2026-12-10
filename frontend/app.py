"""SupplyGuard 4-Screen Streamlit Frontend."""

import json
import os
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import streamlit as st

BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
DEFAULT_API_KEY = os.getenv("SUPPLYGUARD_API_KEY", "supplyguard-dev-key")
SCENARIOS_PATH = Path("data/scenarios/disruption_scenarios.json")

st.set_page_config(
    page_title="SupplyGuard — Supply Chain Disruption Resolver",
    layout="wide",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def load_demo_scenarios() -> List[Dict[str, Any]]:
    if not SCENARIOS_PATH.exists():
        return []
    try:
        return json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []


def fetch_health() -> Optional[Dict[str, Any]]:
    try:
        resp = httpx.get(f"{BACKEND_URL}/health", timeout=3.0)
        return resp.json() if resp.status_code == 200 else None
    except Exception:
        return None


def fetch_recent_incidents() -> List[Dict[str, Any]]:
    try:
        resp = httpx.get(f"{BACKEND_URL}/api/v1/incidents", timeout=3.0)
        return resp.json() if resp.status_code == 200 else []
    except Exception:
        return []


def fetch_incident(incident_id: str) -> Optional[Dict[str, Any]]:
    try:
        resp = httpx.get(f"{BACKEND_URL}/api/v1/incidents/{incident_id}", timeout=5.0)
        return resp.json() if resp.status_code == 200 else None
    except Exception:
        return None


def fetch_audit(incident_id: str) -> Optional[Dict[str, Any]]:
    try:
        resp = httpx.get(f"{BACKEND_URL}/api/v1/incidents/{incident_id}/audit", timeout=5.0)
        return resp.json() if resp.status_code == 200 else None
    except Exception:
        return None


def status_banner(status: str) -> None:
    if status == "COMPLETED":
        st.success(f"Status: {status}")
    elif status == "PAUSED_HITL_REQUIRED":
        st.warning(f"Status: {status} — Human Approval Required")
    else:
        st.error(f"Status: {status}")


def format_inr(value: Any) -> str:
    try:
        return f"₹{float(value):,.2f}"
    except (TypeError, ValueError):
        return f"₹{value}"


# Initialize session state
if "current_report" not in st.session_state:
    st.session_state.current_report = None
if "active_screen" not in st.session_state:
    st.session_state.active_screen = "1. New Disruption"


# ---------------------------------------------------------------------------
# Sidebar: Navigation, Backend Health, Recent Incidents
# ---------------------------------------------------------------------------
with st.sidebar:
    st.title("SupplyGuard")
    st.caption("AI Supply Chain Disruption & SLA Mitigation")

    screens = [
        "1. New Disruption",
        "2. Disruption Analysis",
        "3. Mitigation Recommendation",
        "4. Approval & Final Report",
    ]
    selected_screen = st.radio(
        "Workflow Screens",
        screens,
        index=screens.index(st.session_state.active_screen),
    )
    st.session_state.active_screen = selected_screen

    st.divider()
    st.subheader("System Health")
    health = fetch_health()
    if health:
        st.success(f"Backend: {health.get('status', 'ok').upper()}")
        st.caption(
            f"SQLite: {health.get('database')} | "
            f"MSAs: {health.get('contracts_loaded')} | "
            f"Suppliers: {health.get('erp_vendors_loaded')}"
        )
    else:
        st.error("Backend unreachable")
        st.caption(f"Expected at {BACKEND_URL}")

    st.divider()
    st.subheader("Recent Incidents")
    recent = fetch_recent_incidents()
    if recent:
        options = {
            f"{item['incident_id'][:8]}… ({item['status']})": item["incident_id"]
            for item in recent
        }
        chosen_label = st.selectbox("Load stored incident", ["— Select —"] + list(options.keys()))
        if chosen_label != "— Select —":
            inc_id = options[chosen_label]
            loaded = fetch_incident(inc_id)
            if loaded:
                st.session_state.current_report = loaded
    else:
        st.caption("No incidents processed yet.")


# ---------------------------------------------------------------------------
# SCREEN 1: NEW DISRUPTION
# ---------------------------------------------------------------------------
if st.session_state.active_screen == "1. New Disruption":
    st.header("1. New Disruption Notice")
    st.write(
        "Upload a supplier disruption notice (PDF/TXT), paste alert text, or load one of the "
        "8 official benchmark scenarios to run SupplyGuard end-to-end."
    )

    input_mode = st.radio(
        "Input Source",
        ["Upload PDF / Text Notice", "Load Official Dataset Scenario (SC-01 to SC-08)"],
        horizontal=True,
    )

    if input_mode == "Upload PDF / Text Notice":
        uploaded_file = st.file_uploader("Upload Disruption Notice (PDF or TXT)", type=["pdf", "txt"])
        disruption_text = st.text_area(
            "Or paste disruption email / port notice text",
            height=130,
            placeholder="Example: Aster Components reports a 5-day dispatch delay for BAT-01. PO reference: PO-2001",
        )

        if uploaded_file is not None:
            st.caption(f"Uploaded file: `{uploaded_file.name}` ({uploaded_file.size:,} bytes)")
            if uploaded_file.name.lower().endswith(".txt"):
                preview = uploaded_file.getvalue().decode("utf-8", errors="replace")
                st.code(preview[:1000], language="text")

        with st.expander("Optional Parameters & Guardrails", expanded=False):
            col1, col2 = st.columns(2)
            with col1:
                po_hint = st.text_input("PO ID (optional)", placeholder="e.g., PO-2001")
                supplier_hint = st.text_input("Supplier ID (optional)", placeholder="e.g., SUP-101")
                allow_split = st.checkbox("Allow 2-vendor backup split", value=True)
            with col2:
                idem_key = st.text_input(
                    "Idempotency-Key (change or reuse to test deduplication)",
                    value=f"ui-{uuid.uuid4().hex[:8]}",
                )
                fm_claim = st.checkbox("Force majeure claimed", value=False)
                req_by_override = st.text_input(
                    "Required-by date override (optional, YYYY-MM-DD)", placeholder="e.g., 2026-12-12"
                )

        if st.button("Start Disruption Analysis", type="primary"):
            if not uploaded_file and not disruption_text.strip():
                st.error("Please upload a file or enter disruption text before running analysis.")
            else:
                with st.spinner("Running SupplyGuard analysis pipeline..."):
                    try:
                        form_data: Dict[str, Any] = {
                            "allow_split": str(allow_split).lower(),
                            "force_majeure_claim": str(fm_claim).lower(),
                        }
                        if disruption_text.strip():
                            form_data["disruption_text"] = disruption_text.strip()
                        if po_hint.strip():
                            form_data["po_id"] = po_hint.strip()
                        if supplier_hint.strip():
                            form_data["supplier_id"] = supplier_hint.strip()
                        if req_by_override.strip():
                            form_data["required_by_override"] = req_by_override.strip()

                        files = None
                        if uploaded_file is not None:
                            files = {
                                "file": (
                                    uploaded_file.name,
                                    uploaded_file.getvalue(),
                                    uploaded_file.type or "application/octet-stream",
                                )
                            }

                        resp = httpx.post(
                            f"{BACKEND_URL}/api/v1/incidents/ingest",
                            headers={"Idempotency-Key": idem_key.strip() or str(uuid.uuid4())},
                            data=form_data,
                            files=files,
                            timeout=30.0,
                        )
                        if resp.status_code == 200:
                            st.session_state.current_report = resp.json()
                            st.success("Analysis complete! Review results in Screens 2–4.")
                            status_banner(st.session_state.current_report["status"])
                        else:
                            st.error(f"Backend error ({resp.status_code}): {resp.text}")
                    except Exception as exc:
                        st.error(f"Request failed: {exc}")

    else:
        scenarios = load_demo_scenarios()
        if not scenarios:
            st.warning("No scenarios found at `data/scenarios/disruption_scenarios.json`.")
        else:
            scenario_map = {
                f"{s['scenario_id']} — {s['title']} ({s['po_id']}, {s['supplier_id']})": s
                for s in scenarios
            }
            chosen = st.selectbox("Select Scenario", list(scenario_map.keys()))
            sc = scenario_map[chosen]

            st.subheader("Scenario Preview")
            st.json(
                {
                    "scenario_id": sc["scenario_id"],
                    "po_id": sc["po_id"],
                    "supplier_id": sc["supplier_id"],
                    "sources": sc["sources"],
                    "force_majeure_claim": sc.get("force_majeure_claim", False),
                    "required_by_override": sc.get("required_by_override"),
                }
            )

            col_a, col_b = st.columns(2)
            with col_a:
                sc_idem = st.text_input(
                    "Idempotency-Key",
                    value=sc.get("idempotency_key") or f"demo-{sc['scenario_id'].lower()}-{uuid.uuid4().hex[:4]}",
                )
            with col_b:
                sc_allow_split = st.checkbox(
                    "Allow 2-vendor split",
                    value=bool(sc.get("force_split", True)),
                )

            if st.button("Run Selected Scenario", type="primary"):
                with st.spinner(f"Executing {sc['scenario_id']}..."):
                    try:
                        payload = {
                            "po_id": sc["po_id"],
                            "supplier_id": sc["supplier_id"],
                            "sources": sc["sources"],
                            "force_majeure_claim": sc.get("force_majeure_claim", False),
                            "force_majeure_evidence": sc.get("force_majeure_evidence", []),
                            "required_by_override": sc.get("required_by_override"),
                            "allow_split": sc_allow_split,
                        }
                        resp = httpx.post(
                            f"{BACKEND_URL}/api/v1/incidents/ingest",
                            headers={"Idempotency-Key": sc_idem.strip()},
                            json=payload,
                            timeout=30.0,
                        )
                        if resp.status_code == 200:
                            st.session_state.current_report = resp.json()
                            st.success(f"{sc['scenario_id']} processed! Open Screens 2–4 to inspect.")
                            status_banner(st.session_state.current_report["status"])
                        else:
                            st.error(f"Backend error ({resp.status_code}): {resp.text}")
                    except Exception as exc:
                        st.error(f"Request failed: {exc}")


# ---------------------------------------------------------------------------
# SCREEN 2: DISRUPTION ANALYSIS
# ---------------------------------------------------------------------------
elif st.session_state.active_screen == "2. Disruption Analysis":
    st.header("2. Disruption Analysis")
    report = st.session_state.current_report
    if not report:
        st.info("No incident loaded yet. Run an analysis in Screen 1 or pick a recent incident in the sidebar.")
    else:
        status_banner(report["status"])
        fb = report["financial_breakdown"]
        metrics = report["metrics"]

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Confidence Score", f"{report['confidence_score']:.2f}")
        c2.metric("Base Penalty", format_inr(fb["base_penalty"]))
        c3.metric("Backup Cost", format_inr(fb["backup_cost"]))
        c4.metric("Total Exposure", format_inr(fb["total_exposure"]))

        st.divider()
        col_left, col_right = st.columns(2)
        with col_left:
            st.subheader("Affected Purchase Orders")
            if report["affected_pos"]:
                st.table([{"Affected PO ID": po_id} for po_id in report["affected_pos"]])
            else:
                st.warning("No affected purchase orders matched.")

            st.subheader("Deterministic Financial Breakdown")
            st.write(f"**Currency:** {fb.get('currency', 'INR')}")
            st.write(f"**Grace Period:** {fb.get('grace_period_days', 0)} day(s)")
            st.write(f"**Billable Delay Days:** {fb.get('billable_delay_days', 0)} day(s)")
            st.write(f"**Force Majeure Applied:** {'Yes' if fb.get('force_majeure_applied') else 'No'}")
            st.info(fb.get("breakdown_notes", "No breakdown notes."))

        with col_right:
            st.subheader("Contract Evidence & Citations")
            citations = report.get("citations", [])
            if citations:
                for cite in citations:
                    page_str = f", Page {cite['page_number']}" if cite.get("page_number") else ""
                    st.markdown(f"**{cite['doc_name']} — {cite['section']}{page_str}**")
                    st.caption(f"“{cite['verbatim_quote']}”")
            else:
                st.warning("No governing MSA contract found for this supplier (no citations fabricated).")

            st.subheader("Multi-Source Conflict Alerts")
            conflicts = report.get("conflict_alerts", [])
            if conflicts:
                for alert in conflicts:
                    st.error(
                        f"**Conflict on `{alert['field']}`** — Chosen value: `{alert['chosen_value']}` "
                        f"(confidence penalty: -{alert['confidence_penalty']})"
                    )
                    st.caption(alert["resolution_rule"])
                    st.table(alert.get("sources_compared", []))
            else:
                st.success("No source conflicts detected.")

        st.caption(
            f"Incident ID: `{report['incident_id']}` | "
            f"Latency: {metrics.get('latency_ms', 0)} ms | "
            f"Tokens: {metrics.get('total_tokens', 0)} | "
            f"Est. LLM Cost: ${metrics.get('estimated_cost_usd', 0):.6f}"
        )


# ---------------------------------------------------------------------------
# SCREEN 3: MITIGATION RECOMMENDATION
# ---------------------------------------------------------------------------
elif st.session_state.active_screen == "3. Mitigation Recommendation":
    st.header("3. Mitigation Recommendation")
    report = st.session_state.current_report
    if not report:
        st.info("No incident loaded yet. Run an analysis in Screen 1 or pick a recent incident in the sidebar.")
    else:
        plan = report["recommended_plan"]

        m1, m2, m3 = st.columns(3)
        m1.metric("Strategy", plan.get("strategy", "N/A"))
        m2.metric("Incremental Backup Cost", format_inr(plan.get("extra_cost", 0)))
        eta = plan.get("estimated_arrival_days")
        m3.metric("Estimated Arrival", f"{eta} days" if eta is not None else "N/A")

        st.subheader("Why This Recommendation Was Made")
        if plan.get("meets_deadline"):
            st.success(plan.get("reasoning", ""))
        else:
            st.warning(plan.get("reasoning", "No feasible supplier meets all constraints."))

        st.subheader("Recommended Supplier Allocation")
        allocs = plan.get("allocations", [])
        if allocs:
            if len(allocs) == 2:
                st.info("2-Vendor Split Applied: No single vendor had enough stock to cover the full PO quantity.")
            st.table(
                [
                    {
                        "Vendor ID": a["vendor_id"],
                        "Vendor Name": a["vendor_name"],
                        "Allocated Qty": a["quantity"],
                        "Unit Price (INR)": format_inr(a["unit_price"]),
                        "Subtotal (INR)": format_inr(a["subtotal"]),
                        "ETA (Days)": a["eta_days"],
                    }
                    for a in allocs
                ]
            )
        else:
            st.write("No supplier allocations generated.")

        st.subheader("Rejected Alternatives & Reasons")
        rejected = plan.get("rejected_vendors", [])
        if rejected:
            st.table(
                [
                    {
                        "Vendor ID": r["vendor_id"],
                        "Vendor Name": r["vendor_name"],
                        "Reason Rejected": r["reason"],
                    }
                    for r in rejected
                ]
            )
        else:
            st.caption("No rejected vendors recorded.")


# ---------------------------------------------------------------------------
# SCREEN 4: APPROVAL & FINAL REPORT
# ---------------------------------------------------------------------------
elif st.session_state.active_screen == "4. Approval & Final Report":
    st.header("4. Approval & Final Report")
    report = st.session_state.current_report
    if not report:
        st.info("No incident loaded yet. Run an analysis in Screen 1 or pick a recent incident in the sidebar.")
    else:
        incident_id = report["incident_id"]
        # Always refresh latest persisted status from backend
        latest = fetch_incident(incident_id)
        if latest:
            report = latest
            st.session_state.current_report = latest

        status_banner(report["status"])

        audit = fetch_audit(incident_id)
        if audit and audit.get("saved_state", {}).get("hitl_reasons"):
            st.subheader("Risk & Approval Assessment")
            for reason in audit["saved_state"]["hitl_reasons"]:
                st.write(f"- {reason}")

        # Show Approve / Reject controls when paused for human approval
        if report["status"] == "PAUSED_HITL_REQUIRED":
            st.divider()
            st.subheader("Human-in-the-Loop Decision")
            st.caption(
                "Approving resumes directly from persisted SQLite state without re-running earlier LLM calls."
            )
            col1, col2 = st.columns(2)
            with col1:
                approver = st.text_input("Reviewer Name", value="ops_manager")
            with col2:
                api_key = st.text_input("X-API-Key", value=DEFAULT_API_KEY, type="password")
            notes = st.text_input("Decision Notes", placeholder="e.g., Approved after confirming port closure")

            b1, b2 = st.columns(2)
            with b1:
                if st.button("Approve & Finalize Incident", type="primary"):
                    resp = httpx.post(
                        f"{BACKEND_URL}/api/v1/incidents/{incident_id}/approve",
                        headers={"X-API-Key": api_key},
                        json={"approver": approver, "notes": notes},
                        timeout=10.0,
                    )
                    if resp.status_code == 200:
                        st.session_state.current_report = resp.json()
                        st.success("Incident approved and finalized!")
                        st.rerun()
                    else:
                        st.error(f"Approval failed ({resp.status_code}): {resp.text}")
            with b2:
                if st.button("Reject Incident"):
                    resp = httpx.post(
                        f"{BACKEND_URL}/api/v1/incidents/{incident_id}/reject",
                        headers={"X-API-Key": api_key},
                        json={"approver": approver, "notes": notes or "Rejected by reviewer"},
                        timeout=10.0,
                    )
                    if resp.status_code == 200:
                        st.session_state.current_report = resp.json()
                        st.warning("Incident rejected and marked FAILED.")
                        st.rerun()
                    else:
                        st.error(f"Rejection failed ({resp.status_code}): {resp.text}")

        if audit and audit.get("audit_logs"):
            st.divider()
            st.subheader("Audit Trail")
            st.table(
                [
                    {
                        "Timestamp (UTC)": entry["created_at"],
                        "Action": entry["action"],
                        "Actor": entry["actor"],
                        "Notes": entry["notes"],
                    }
                    for entry in audit["audit_logs"]
                ]
            )

        st.divider()
        st.subheader("Final MitigationReport (Official Schema)")
        report_json = json.dumps(report, indent=2)
        st.download_button(
            label="Download MitigationReport JSON",
            data=report_json,
            file_name=f"mitigation_report_{incident_id[:8]}.json",
            mime="application/json",
        )
        st.json(report)
