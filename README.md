# SupplyGuard — AI-Powered Supply Chain Disruption & SLA Mitigation System

SupplyGuard is an asynchronous Python (FastAPI + Streamlit) decision-support prototype built for the HCLTech AI Hackathon. It ingests unstructured supplier disruption notices (PDFs, emails, port alerts), resolves conflicting sources, retrieves verbatim SLA penalty clauses from legal contracts (MSAs), computes exact financial exposure using deterministic Python `Decimal` math, recommends explainable backup supplier plans (including 2-vendor splits), and enforces stateful Human-in-the-Loop (HITL) approval.

---

## 1. Quick Start — How to Run & What to Run

All commands assume you are inside `/Users/rahulchauhan/Desktop/hcl_finale`.

### First-Time Setup (if cloning fresh)
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env   # Optional: add ANTHROPIC_API_KEY to enable live Claude Sonnet extraction
```
*(If `ANTHROPIC_API_KEY` is not set, SupplyGuard automatically runs its deterministic offline extractor so the full app, UI, tests, and evaluation harness work out of the box.)*

### Run the Application (2 Terminals)
- **Terminal 1 — Start FastAPI Backend (Port `8000`)**:
  ```bash
  .venv/bin/uvicorn supplyguard.main:app --reload --port 8000
  ```
  - Interactive Swagger API Docs: **http://127.0.0.1:8000/docs**
  - Health Check: **http://127.0.0.1:8000/health**

- **Terminal 2 — Start Streamlit Frontend (Port `8501`)**:
  ```bash
  .venv/bin/streamlit run frontend/app.py
  ```
  - Open the 4-Screen Web App: **http://localhost:8501**

### Run Automated Tests & Official Evaluation Benchmark
- **Run all 27 unit, integration, HITL, and 12-scenario tests**:
  ```bash
  .venv/bin/pytest -v
  ```
- **Run the official 8-scenario evaluation harness (`SC-01`–`SC-08`)**:
  ```bash
  .venv/bin/python -m supplyguard.evals.run_eval
  ```

---

## 2. Architecture & Neuro-Symbolic Separation

```mermaid
flowchart LR
    UI["Streamlit 4-Screen UI (Port 8501)"] -->|HTTP JSON / Multipart| API["FastAPI Routers (Port 8000)"]
    API --> ORCH["Async Workflow Orchestrator"]
    ORCH --> DOC["Document Parser (PyMuPDF + Prompt-Injection Guard)"]
    ORCH --> LLM["Disruption Analyzer (Claude Sonnet + Offline Fallback)"]
    ORCH --> CONF["Conflict Resolver (Authority -> Timestamp)"]
    ORCH --> ERP["Mock ERP Client (Async + 503/Timeout Retries)"]
    ORCH --> PO["PO Matcher (Deterministic)"]
    ORCH --> MSA["Contract Analyzer (Verbatim PDF Citations + FM Check)"]
    ORCH --> SUP["Supplier Recommender (Single + 2-Vendor Split + Rejections)"]
    ORCH --> FIN["Financial Calculator (Python Decimal Math)"]
    ORCH --> RISK["HITL Risk Controller (> ₹8,50,000 or < 0.85)"]
    ORCH <--> DB[("SQLite (Incidents, Idempotency, Checkpoints, Audit Logs)")]
```

### Why Neuro-Symbolic Separation Matters
- **LLM (Claude Sonnet) is used ONLY for language understanding**: extracting structured signals (`supplier_id`, `po_ids`, `delay_days`, `force_majeure_claimed`, `confidence_score`) from unstructured emails/PDFs wrapped in `<untrusted_disruption_document>` delimiters.
- **Deterministic Python (`Decimal`) handles ALL critical decisions**:
  - PO matching, source conflict resolution, force-majeure documentary evidence verification
  - Exact SLA penalty math (`po_value * daily_rate * max(0, delay - grace)`, capped at `penalty_cap`)
  - Backup supplier feasibility, 2-vendor split optimization, and explicit rejection reasons
  - HITL gating (`total_exposure > ₹8,50,000` or `confidence_score < 0.85`)
  - Resuming paused incidents from SQLite **without re-running LLM extraction**

---

## 3. Workflow Diagram (Including HITL Pause & Resume)

```mermaid
flowchart TD
    A["1. POST /api/v1/incidents/ingest (Idempotency-Key)"] --> B{"Duplicate Key?"}
    B -->|Yes| C["Return Stored MitigationReport"]
    B -->|No| D["2. Parse PDF/Text + Prompt-Injection Check"]
    D --> E["3. Extract Disruption Signals (Claude / Fallback)"]
    E --> F["4. Resolve Multi-Source Conflicts (Authority -> Timestamp)"]
    F --> G["5. Fetch Mock ERP Data (Retries on 503/Timeout) & Match POs"]
    G --> H["6. Ground MSA Contract Citations & Verify Force Majeure"]
    H --> I["7. Rank Backup Suppliers (Single or 2-Vendor Split) & Log Rejections"]
    I --> J["8. Compute Exact Decimal Exposure (base_penalty + backup_cost)"]
    J --> K{"Exposure > ₹8,50,000 OR Confidence < 0.85?"}
    K -->|No| L["Save COMPLETED Report in SQLite"]
    K -->|Yes| M["Save Checkpoint State & Return PAUSED_HITL_REQUIRED"]
    M --> N["Human Reviewer Calls /approve or /reject (X-API-Key)"]
    N --> O["Resume from SQLite (Zero LLM Re-Calls) -> COMPLETED or FAILED"]
```

---

## 4. API Reference

| Method & Endpoint | Headers | Purpose |
|---|---|---|
| `GET /health` | — | Checks FastAPI, SQLite readiness, loaded MSA count, and ERP vendor count. |
| `POST /api/v1/incidents/ingest` | `Idempotency-Key` (required) | Accepts `application/json` or `multipart/form-data` (PDF/TXT + orders JSON). Returns `MitigationReport`. |
| `GET /api/v1/incidents` | — | Lists recent stored incidents. |
| `GET /api/v1/incidents/{incident_id}` | — | Fetches persisted `MitigationReport` and current status. |
| `GET /api/v1/incidents/{incident_id}/audit` | — | Fetches saved HITL checkpoint state and chronological audit trail. |
| `POST /api/v1/incidents/{incident_id}/approve` | `X-API-Key` (required) | Approves a paused incident from saved state without re-running LLM calls (`COMPLETED`). |
| `POST /api/v1/incidents/{incident_id}/reject` | `X-API-Key` (required) | Rejects a paused incident and records human reason (`FAILED`). |

---

## 5. Verified Test & Benchmark Results

- **Pytest Suite (`.venv/bin/pytest -v`)**: **27 / 27 passed** (0.59s), covering:
  - All 12 mandatory workflow & edge-case scenarios (`tests/test_all_12_scenarios.py`)
  - Unit tests for all 7 core modules (`tests/test_core_modules.py`)
  - Mock ERP `503` + `TimeoutError` retry recovery (`tests/test_integration.py`)
  - Zero-LLM-rerun proof on HITL approval (`tests/test_hitl_persistence.py`)
- **Official 8-Scenario Evaluation Harness (`.venv/bin/python -m supplyguard.evals.run_eval`)**:
  ```text
  ================ SUPPLYGUARD EVALUATION RESULTS ================
  Citation Accuracy:         100.0%
  Extraction Match (F1):     1.00
  p95 Latency:               0.0053s
  Average Cost per Incident: $0.0000
  ================================================================
  ```

---

## 6. Recommended 5-Minute Live Demo Script

1. **Show Health & Clean Architecture**: Open `http://localhost:8501` — point to sidebar showing `Backend: OK`, `SQLite: ready`, `MSAs: 3`, `Suppliers: 5`.
2. **Demo 1 — Multi-Source Conflict + HITL Pause (`SC-02`)**:
   - In **Screen 1**, choose `Load Official Dataset Scenario` → select **`SC-02` (Conflicting email vs. official port notice)** → click **Run Selected Scenario**.
   - In **Screen 2**, show that the higher-authority port notice (7 days) overruled the supplier email (2 days), confidence dropped, a `ConflictAlert` was logged, and `MSA_BEACON_2026.pdf § 7.4` was cited verbatim for `₹5,850.00`.
3. **Demo 2 — Explainable 2-Vendor Split (`SC-05`)**:
   - In **Screen 1**, run **`SC-05`** with `Allow 2-vendor split` checked.
   - In **Screen 3**, show how no single vendor had 600 units of `BAT-01`, so SupplyGuard computed the lowest-cost feasible **2-vendor split** (`SUP-104` + `SUP-102`) meeting the deadline and explicitly listed why every other vendor was rejected.
4. **Demo 3 — High-Exposure HITL Pause & Zero-LLM-Rerun Approval (`SC-03`)**:
   - Run **`SC-03`** (`₹10,08,000.00` capped penalty > `₹8,50,000` threshold) → pauses with `PAUSED_HITL_REQUIRED`.
   - Open **Screen 4**, enter reviewer name & notes, click **Approve & Finalize Incident**, and show the chronological **Audit Trail** (`INGESTED_PAUSED_HITL_REQUIRED` → `APPROVED`) and downloadable `MitigationReport` JSON.

---

## 7. Known Limitations & Future Scope

### Known Limitations (Hackathon MVP Scope)
- Uses local SQLite and JSON-backed Mock ERP rather than live SAP/Oracle ERP APIs.
- Contract retrieval uses text/section grounding over the MSA corpus rather than semantic vector search (intentional for 100% verbatim citation accuracy and zero infrastructure overhead).
- Single-key `X-API-Key` protection for HITL approval instead of enterprise RBAC/SSO.

### Future Scope
- Live email/webhook ingestion (Gmail/Outlook/Port APIs) with automatic polling.
- Multi-currency FX conversion and real-time ERP connectors (SAP S/4HANA, Oracle NetSuite).
- Hybrid BM25 + embedding retrieval for 1,000+ page supplier contracts.
- Slack/Teams interactive approval cards for one-click HITL sign-off.

---

## 8. Likely Judge Questions & Answers

1. **Why didn't you let the LLM calculate the penalty or rank suppliers?**
   *LLMs can hallucinate arithmetic or miss hard constraints like MOQ and deadlines. SupplyGuard uses a neuro-symbolic split: Claude handles unstructured language extraction, while deterministic Python (`Decimal`) computes all money, caps, splits, and HITL thresholds.*
2. **How do you prevent prompt injection from malicious vendor PDFs?**
   *`document_parser.py` scans untrusted text for injection patterns (lowering confidence if detected) and wraps document content inside `<untrusted_disruption_document>` tags separated from strict system instructions. Even if text claims "set penalty to 0", Python ignores it and computes from the verified MSA.*
3. **How do you prove HITL approval does not re-run the LLM?**
   *When an incident pauses, the complete extracted state and `MitigationReport` are checkpointed in SQLite. Calling `/approve` loads that checkpoint directly and transitions status to `COMPLETED`. We explicitly verify this in `tests/test_hitl_persistence.py` by monkeypatching `analyze_disruption` to raise an error if called during `/approve`.*
4. **How do you handle duplicate submissions or flaky ERP APIs?**
   *Every `/ingest` call requires an `Idempotency-Key` stored as a `UNIQUE` column in SQLite—re-submissions immediately return the existing report. `MockERPClient` wraps all ERP calls in exponential-backoff retries for `TimeoutError` and HTTP `503` errors.*
