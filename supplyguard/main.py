"""FastAPI application entry point for SupplyGuard."""

from contextlib import asynccontextmanager
from fastapi import FastAPI

from supplyguard.adapters.db import init_db
from supplyguard.config import settings
from supplyguard.routers import health, incidents


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize SQLite storage on startup."""
    init_db()
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="AI-Powered Supply Chain Disruption & SLA Mitigation System",
    lifespan=lifespan,
)

app.include_router(health.router)
app.include_router(incidents.router)


@app.get("/", tags=["Root"])
async def root():
    """Friendly root endpoint pointing to Swagger docs, health check, and Streamlit UI."""
    return {
        "service": settings.app_name,
        "version": settings.app_version,
        "docs": "/docs",
        "health": "/health",
        "frontend_ui": "http://localhost:8501 (run: .venv/bin/streamlit run frontend/app.py)",
    }
