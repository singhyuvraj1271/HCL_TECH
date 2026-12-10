"""Central configuration for SupplyGuard."""

from decimal import Decimal
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "SupplyGuard"
    app_version: str = "0.1.0"

    # LLM configuration
    anthropic_api_key: str = ""
    claude_model: str = "claude-sonnet-4-20250514"

    # Security for approval endpoint (X-API-Key)
    supplyguard_api_key: str = "supplyguard-dev-key"

    # Official HITL thresholds: ₹8,50,000 ($10,000) or confidence < 0.85
    hitl_exposure_threshold: Decimal = Decimal("850000")
    hitl_confidence_threshold: float = 0.85
    default_currency: str = "INR"

    # Storage and starter-kit data directories
    database_path: str = "supplyguard.db"
    data_dir: str = "data"
    incident_date: str = "2026-12-10"

    # Backend URL for frontend
    backend_url: str = "http://127.0.0.1:8000"

    @property
    def data_path(self) -> Path:
        return Path(self.data_dir)

    @property
    def contracts_path(self) -> Path:
        return self.data_path / "contracts"

    @property
    def scenarios_path(self) -> Path:
        return self.data_path / "scenarios"

    @property
    def evals_path(self) -> Path:
        return self.data_path / "evals"


settings = Settings()
