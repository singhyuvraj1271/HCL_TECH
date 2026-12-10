"""Health check router."""

from fastapi import APIRouter

from supplyguard.adapters.db import check_db_health
from supplyguard.adapters.sample_loader import list_contract_files, load_sample_vendors
from supplyguard.schemas import HealthResponse

router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Return readiness status for application, SQLite database, and loaded data."""
    db_ok = check_db_health()
    contracts_count = len(list_contract_files())
    vendors_count = len(load_sample_vendors())
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        database="ready" if db_ok else "error",
        contracts_loaded=contracts_count,
        erp_vendors_loaded=vendors_count,
    )
