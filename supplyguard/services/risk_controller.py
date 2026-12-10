"""Deterministic HITL risk and approval gate controller."""

from decimal import Decimal
from typing import List, Optional, Tuple

from supplyguard.config import settings
from supplyguard.schemas import IncidentStatus


def evaluate_hitl_requirement(
    total_exposure: Decimal,
    confidence_score: float,
    exposure_threshold: Optional[Decimal] = None,
    confidence_threshold: Optional[float] = None,
) -> Tuple[IncidentStatus, List[str]]:
    """
    Apply official SupplyGuard HITL approval rules:
      - Pause if total_exposure > ₹8,50,000 (strict greater-than)
      - Pause if confidence_score < 0.85
    Returns: (IncidentStatus, reasons)
    """
    exp_limit = exposure_threshold if exposure_threshold is not None else settings.hitl_exposure_threshold
    conf_limit = (
        confidence_threshold if confidence_threshold is not None else settings.hitl_confidence_threshold
    )

    reasons: List[str] = []
    if total_exposure > exp_limit:
        reasons.append(
            f"Total financial exposure (INR {total_exposure}) exceeds HITL threshold (INR {exp_limit})."
        )
    if confidence_score < conf_limit:
        reasons.append(
            f"Confidence score ({confidence_score:.2f}) is below HITL threshold ({conf_limit:.2f})."
        )

    if reasons:
        return IncidentStatus.PAUSED_HITL_REQUIRED, reasons
    return IncidentStatus.COMPLETED, ["Within automated risk and confidence thresholds."]
