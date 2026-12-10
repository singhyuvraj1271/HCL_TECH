from enum import Enum
from pydantic import BaseModel

class Status(str, Enum):
    COMPLETED="COMPLETED"; PAUSED="PAUSED_HITL_REQUIRED"; FAILED="FAILED"

class MitigationReport(BaseModel):
    incident_id: str
    status: Status
    confidence_score: float
    affected_pos: list[str]
    financial_breakdown: dict   # Decimal values serialised as strings
    recommended_plan: dict
    citations: list[dict]
    conflict_alerts: list[dict]
    metrics: dict
