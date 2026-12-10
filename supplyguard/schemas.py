"""Pydantic v2 schemas matching the official SupplyGuard MitigationReport contract."""

from decimal import Decimal
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class IncidentStatus(str, Enum):
    COMPLETED = "COMPLETED"
    PAUSED_HITL_REQUIRED = "PAUSED_HITL_REQUIRED"
    FAILED = "FAILED"


class FinancialBreakdown(BaseModel):
    """Deterministic financial calculation output using Decimal precision."""

    base_penalty: Decimal = Field(default=Decimal("0.00"))
    backup_cost: Decimal = Field(default=Decimal("0.00"))
    total_exposure: Decimal = Field(default=Decimal("0.00"))
    currency: str = Field(default="INR")
    grace_period_days: int = Field(default=0)
    billable_delay_days: int = Field(default=0)
    force_majeure_applied: bool = Field(default=False)
    breakdown_notes: str = Field(default="")


class VendorAllocation(BaseModel):
    """Single backup supplier allocation (supports 1-vendor or 2-vendor splits)."""

    vendor_id: str
    vendor_name: str
    quantity: int
    unit_price: Decimal
    subtotal: Decimal
    eta_days: int


class RejectedVendor(BaseModel):
    """Explainable rejection record for non-selected suppliers."""

    vendor_id: str
    vendor_name: str
    reason: str


class RecommendedPlan(BaseModel):
    """Chosen mitigation strategy with explainable vendor selection."""

    strategy: str = Field(
        default="NO_ACTION",
        description="e.g., SINGLE_BACKUP, TWO_VENDOR_SPLIT, NO_FEASIBLE_SUPPLIER, FORCE_MAJEURE_HOLD",
    )
    allocations: List[VendorAllocation] = Field(default_factory=list)
    extra_cost: Decimal = Field(default=Decimal("0.00"))
    estimated_arrival_days: Optional[int] = Field(default=None)
    meets_deadline: bool = Field(default=False)
    reasoning: str = Field(default="")
    rejected_vendors: List[RejectedVendor] = Field(default_factory=list)


class Citation(BaseModel):
    """Exact contract evidence citation."""

    doc_name: str
    section: str
    verbatim_quote: str
    page_number: Optional[int] = Field(default=None)


class ConflictAlert(BaseModel):
    """Multi-source conflict resolution log entry."""

    field: str
    sources_compared: List[Dict[str, Any]] = Field(default_factory=list)
    chosen_value: Any
    resolution_rule: str
    confidence_penalty: float = Field(default=0.0)


class PerformanceMetrics(BaseModel):
    """Execution telemetry required by the official spec."""

    latency_ms: float = Field(default=0.0)
    total_tokens: int = Field(default=0)
    estimated_cost_usd: float = Field(default=0.0)


class MitigationReport(BaseModel):
    """Official SupplyGuard Output Data Contract."""

    incident_id: str
    status: IncidentStatus
    confidence_score: float = Field(ge=0.0, le=1.0)
    affected_pos: List[str] = Field(default_factory=list)
    financial_breakdown: FinancialBreakdown = Field(default_factory=FinancialBreakdown)
    recommended_plan: RecommendedPlan = Field(default_factory=RecommendedPlan)
    citations: List[Citation] = Field(default_factory=list)
    conflict_alerts: List[ConflictAlert] = Field(default_factory=list)
    metrics: PerformanceMetrics = Field(default_factory=PerformanceMetrics)


class ApprovalRequest(BaseModel):
    """Optional metadata payload for human approval or rejection."""

    approver: str = Field(default="ops_manager")
    notes: str = Field(default="")


class HealthResponse(BaseModel):
    status: str
    database: str
    contracts_loaded: int
    erp_vendors_loaded: int
