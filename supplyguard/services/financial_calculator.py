"""Deterministic Decimal financial penalty and exposure calculations."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional, Tuple

from supplyguard.schemas import FinancialBreakdown
from supplyguard.services.contract_analyzer import ContractTerms

TWO_PLACES = Decimal("0.01")


def _q2(value: Decimal) -> Decimal:
    """Quantize a Decimal monetary value to 2 decimal places using HALF_UP."""
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def calculate_po_penalty(
    po_value_inr: Decimal,
    delay_days: int,
    contract: Optional[ContractTerms],
    force_majeure_accepted: Optional[bool] = None,
) -> Tuple[Decimal, int, int, str]:
    """
    Compute late-delivery liquidated damages for a single Purchase Order using Decimal math.

    Formula:
      billable_days = max(0, delay_days - grace_period_days)
      raw_penalty   = po_value * (daily_penalty_rate_pct / 100) * billable_days
      cap           = po_value * (penalty_cap_pct / 100)
      penalty       = min(raw_penalty, cap)

    Returns: (penalty_inr, grace_period_days, billable_days, note)
    """
    if contract is None:
        return (
            Decimal("0.00"),
            0,
            0,
            "No governing MSA contract found for supplier; base penalty is INR 0.00.",
        )

    if force_majeure_accepted is True:
        return (
            Decimal("0.00"),
            contract.grace_period_days,
            0,
            f"Force majeure verified under {contract.doc_name} {contract.force_majeure_section}; penalty waived.",
        )

    billable_days = max(0, delay_days - contract.grace_period_days)
    if billable_days == 0:
        return (
            Decimal("0.00"),
            contract.grace_period_days,
            0,
            f"Delay ({delay_days}d) is within the {contract.grace_period_days}d grace period ({contract.doc_name} {contract.penalty_section}).",
        )

    daily_rate = contract.daily_penalty_rate_pct / Decimal("100")
    cap_rate = contract.penalty_cap_pct / Decimal("100")

    raw_penalty = po_value_inr * daily_rate * Decimal(billable_days)
    penalty_cap = po_value_inr * cap_rate
    final_penalty = _q2(min(raw_penalty, penalty_cap))

    capped_note = " (capped at maximum)" if raw_penalty > penalty_cap else ""
    note = (
        f"{billable_days} billable day(s) ({delay_days}d - {contract.grace_period_days}d grace) "
        f"at {contract.daily_penalty_rate_pct}%/day on INR {_q2(po_value_inr)}{capped_note} "
        f"= INR {final_penalty} [{contract.doc_name} {contract.penalty_section}]."
    )
    return final_penalty, contract.grace_period_days, billable_days, note


def calculate_financial_breakdown(
    affected_pos: List[Dict[str, Any]],
    delay_days: int,
    contract: Optional[ContractTerms],
    backup_cost: Decimal = Decimal("0.00"),
    force_majeure_accepted: Optional[bool] = None,
    currency: str = "INR",
) -> FinancialBreakdown:
    """
    Aggregate deterministic financial exposure across all affected POs.
    total_exposure = base_penalty + backup_cost
    """
    total_penalty = Decimal("0.00")
    notes: List[str] = []
    grace_days = contract.grace_period_days if contract else 0
    billable_days = 0

    for po in affected_pos:
        po_val = Decimal(str(po.get("po_value_inr", "0.00")))
        penalty, grace_days, billable_days, note = calculate_po_penalty(
            po_value_inr=po_val,
            delay_days=delay_days,
            contract=contract,
            force_majeure_accepted=force_majeure_accepted,
        )
        total_penalty += penalty
        notes.append(f"{po.get('po_id', 'UNKNOWN')}: {note}")

    base_penalty = _q2(total_penalty)
    clean_backup = _q2(max(Decimal("0.00"), backup_cost))
    total_exposure = _q2(base_penalty + clean_backup)

    return FinancialBreakdown(
        base_penalty=base_penalty,
        backup_cost=clean_backup,
        total_exposure=total_exposure,
        currency=currency,
        grace_period_days=grace_days,
        billable_delay_days=billable_days,
        force_majeure_applied=(force_majeure_accepted is True),
        breakdown_notes=" | ".join(notes) if notes else "No affected purchase orders.",
    )
