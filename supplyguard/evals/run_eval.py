"""
Automated Evaluation Harness for SupplyGuard.

Runs all 8 benchmark scenarios from data/scenarios/disruption_scenarios.json against
data/evals/ground_truth.json and prints the official submission summary:
  - Citation Accuracy
  - Extraction Match (F1)
  - p95 Latency
  - Average Cost per Incident
"""

import asyncio
import math
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List

from supplyguard.adapters.db import init_db
from supplyguard.adapters.sample_loader import (
    load_contract_index,
    load_ground_truth,
    load_scenarios,
)
from supplyguard.orchestration.workflow import run_disruption_workflow


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def _expected_doc_for_supplier(supplier_id: str, contract_index: List[Dict[str, Any]]) -> str:
    target = supplier_id.upper()
    for entry in contract_index:
        covered = [str(s).upper() for s in entry.get("supplier_ids", [])]
        if entry.get("supplier_id"):
            covered.append(str(entry["supplier_id"]).upper())
        if target in covered:
            return str(entry["doc_name"])
    return ""


async def run_evaluation(use_llm: bool = False) -> Dict[str, Any]:
    """Execute all 8 scenarios in an isolated SQLite DB and compute benchmark metrics."""
    scenarios = load_scenarios()
    gt_by_id = {row["scenario_id"]: row for row in load_ground_truth()}
    contract_index = load_contract_index()

    latencies_ms: List[float] = []
    costs_usd: List[float] = []
    citation_hits = 0
    citation_total = 0

    tp = 0
    fp = 0
    fn = 0
    per_scenario_results: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = str(Path(tmp_dir) / "eval_supplyguard.db")
        init_db(db_path)

        for sc in scenarios:
            sid = sc["scenario_id"]
            gt = gt_by_id[sid]

            report = await run_disruption_workflow(
                idempotency_key=f"eval-{sid.lower()}",
                sources=sc["sources"],
                po_id_hint=sc["po_id"],
                supplier_id_hint=sc["supplier_id"],
                force_majeure_claim=sc.get("force_majeure_claim", False),
                force_majeure_evidence=sc.get("force_majeure_evidence", []),
                required_by_override=sc.get("required_by_override"),
                allow_split=bool(sc.get("force_split", False)),
                confidence_override=sc.get("confidence_score"),
                use_llm=use_llm,
                db_path=db_path,
            )

            latencies_ms.append(report.metrics.latency_ms)
            costs_usd.append(report.metrics.estimated_cost_usd)

            # 1. Citation Accuracy
            expected_doc = _expected_doc_for_supplier(sc["supplier_id"], contract_index)
            citation_total += 1
            if not expected_doc:
                # Correctly emitted zero fabricated citations when no MSA exists
                if len(report.citations) == 0:
                    citation_hits += 1
            else:
                if any(c.doc_name == expected_doc and c.verbatim_quote for c in report.citations):
                    citation_hits += 1

            # 2. Extraction & Decision Match (POs, conflict flag, penalty, status)
            checks = [
                set(report.affected_pos) == set(gt["affected_pos"]),
                (len(report.conflict_alerts) > 0) == bool(gt["conflict_detected"]),
                report.financial_breakdown.base_penalty == Decimal(gt["base_penalty_inr"]),
                report.status.value == gt["expected_status"],
                report.recommended_plan.strategy == gt["recommended_plan_status"],
            ]
            for ok in checks:
                if ok:
                    tp += 1
                else:
                    fp += 1
                    fn += 1

            per_scenario_results.append(
                {
                    "scenario_id": sid,
                    "expected_status": gt["expected_status"],
                    "actual_status": report.status.value,
                    "expected_penalty": gt["base_penalty_inr"],
                    "actual_penalty": str(report.financial_breakdown.base_penalty),
                    "strategy": report.recommended_plan.strategy,
                    "passed": all(checks),
                }
            )

    citation_accuracy = (citation_hits / citation_total * 100.0) if citation_total else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    p95_sec = _percentile(latencies_ms, 95) / 1000.0
    avg_cost = (sum(costs_usd) / len(costs_usd)) if costs_usd else 0.0

    return {
        "citation_accuracy_pct": citation_accuracy,
        "extraction_f1": f1,
        "p95_latency_s": p95_sec,
        "avg_cost_usd": avg_cost,
        "scenarios": per_scenario_results,
    }


def main() -> None:
    results = asyncio.run(run_evaluation(use_llm=False))
    print("\nPer-Scenario Summary:")
    for row in results["scenarios"]:
        mark = "PASS" if row["passed"] else "FAIL"
        print(
            f"  [{mark}] {row['scenario_id']}: status={row['actual_status']} "
            f"(expected {row['expected_status']}), "
            f"base_penalty=INR {row['actual_penalty']} (expected {row['expected_penalty']}), "
            f"plan={row['strategy']}"
        )

    print("\n================ SUPPLYGUARD EVALUATION RESULTS ================")
    print(f"Citation Accuracy:         {results['citation_accuracy_pct']:.1f}%")
    print(f"Extraction Match (F1):     {results['extraction_f1']:.2f}")
    print(f"p95 Latency:               {results['p95_latency_s']:.4f}s")
    print(f"Average Cost per Incident: ${results['avg_cost_usd']:.4f}")
    print("================================================================")


if __name__ == "__main__":
    main()
