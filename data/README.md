# SupplyGuard synthetic dataset — aligned to candidate specification

## Contents
- Mock ERP: `suppliers.json/.csv`, `purchase_orders.json/.csv`, `inventory.json`.
- Legal corpus: three generated MSA PDFs in `contracts/`, plus machine-readable `contract_index.json`.
- Test set: eight disruption cases in `scenarios/`, each with unstructured notice text and structured request payload.
- Evaluation: `evals/ground_truth.json` contains expected source resolution, conflict flag, penalty, backup premium, total exposure, recommendation, and HITL status.

## Explicit demo assumptions (the brief does not define a precise penalty formula)
1. Incident date: 2026-12-10. PO required-by dates use ISO format.
2. Penalty = PO line value × daily penalty percentage × max(0, delay days − grace days), capped at PO line value × penalty cap percentage.
3. Backup cost = positive incremental premium: max(0, replacement extended cost − original PO line value) for the allocated quantity.
4. Total exposure = base penalty + backup cost.
5. Supplier feasibility requires active status, product coverage, MOQ compliance, stock availability, and lead time within days remaining to the PO required-by date.
6. Source conflicts: highest authority wins; if authority ties, latest timestamp wins. Record conflict and reduce confidence. SC-02 resolves to the official port notice (authority 3) rather than the earlier supplier email (authority 2).
7. Force majeure is never auto-accepted. Contract evidence requirements must be met; SC-06 intentionally has no evidence.
8. HITL if exposure > INR 850,000 OR confidence < 0.85. Exposure comparison is strict greater-than.
9. Maximum two backup suppliers per PO. If none meets feasibility constraints, return `NO_FEASIBLE_SUPPLIER`.
10. Money is stored as decimal strings; use Python `Decimal`, never float, for calculations.

## Contract mapping
MSA_ASTER_2026.pdf applies to SUP-101 and SUP-104. MSA_BEACON_2026.pdf applies to SUP-102. MSA_CREST_2026.pdf applies to SUP-103. SUP-105 is represented as a backup vendor only and has no affected PO requiring a separate MSA in this three-contract demo corpus.

## Required API routes and output fields
`POST /api/v1/incidents/ingest` (Idempotency-Key), `GET /api/v1/incidents/{incident_id}`, `POST /api/v1/incidents/{incident_id}/approve` (X-API-Key), and `GET /health`.
MitigationReport fields: incident_id, status, confidence_score, affected_pos, financial_breakdown (base_penalty, backup_cost, total_exposure), recommended_plan, citations (doc_name, section, verbatim quote), conflict_alerts, metrics (latency_ms, total_tokens, estimated_cost_usd).
Persist paused state and resume from saved state after approval without repeating earlier LLM extraction.

All records and contracts are synthetic and intended only for hackathon demonstration.
