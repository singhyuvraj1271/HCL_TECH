# SupplyGuard

## Run (Python 3.10+)
    python -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    uvicorn main:app --reload        # API docs: http://localhost:8000/docs
    streamlit run ui.py              # second terminal: http://localhost:8501
    python evals/run_eval.py         # 8 test cases
Or: `docker-compose up --build`. Run commands from the project folder.

Approval key: `dev-secret` (change with the `API_KEY` env var).

## LLM (optional)
Without a key, regex extraction is used. For an OpenAI-compatible provider, set these in the shell (`.env` is not auto-loaded by uvicorn):
`LLM_API_KEY`, `LLM_BASE_URL` (ends in /v1 or equivalent), `LLM_MODEL`, `PRICE_IN_PER_M`, `PRICE_OUT_PER_M`.

## Architecture
Streamlit → FastAPI `routers` → `orchestration/workflow` → extraction (LLM/regex) → contract clause retrieval → Decimal penalty + vendor selection → HITL gate → SQLite.

A plain pipeline is used instead of an agent framework: the steps are fixed, so it is easier to test and explain.

**Maths separation:** the LLM only extracts values, which are accepted only if they appear in the source text. All money is computed in `services/calc.py` with Decimal.

**Guardrails:** Idempotency-Key, untrusted text kept apart from system instructions, injection flag lowers confidence, ERP retries on timeout/5xx (`ERP_URL`), API key on approval. Approval resumes from saved state with no LLM calls.

## Assumptions to check against the official starter kit
- **All data in `data/` and `evals/cases.json` is synthetic.** Eval scores only show the code agrees with our own examples.
- `total_exposure` = penalty + backup premium over the PO value (`BACKUP_COST_MODE=total` uses full backup spend).
- Force majeure waives the penalty and sends the case to review.
- Backup arrival = `as_of_date` + lead days, and must be by `required_by` or the PO delivery date.
- Notices carry `Source:` and `Date:` (YYYY-MM-DD) lines. Authority ranks first, then date. These lines are not authenticated.
- Contracts are `data/contracts/<supplier_id>.pdf` with numbered section headings.
- Confidence deductions are our own heuristic.

## Using the real starter kit
Replace `data/contracts/`, `data/vendors.json`, `data/orders.json` and `evals/cases.json`, mapping field names to the samples. Do not rerun `make_samples.py` afterwards.
