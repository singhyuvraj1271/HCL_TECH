"""Loader for the SupplyGuard dataset (ERP JSONs, MSA PDFs, contract index, scenarios, evals)."""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from supplyguard.config import settings


def load_json_file(path: Path) -> Any:
    """Load and parse a JSON file cleanly."""
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def list_contract_files(contracts_dir: Optional[Path] = None) -> List[Path]:
    """List available MSA contract PDFs (or fallback .txt) in data/contracts/."""
    directory = contracts_dir or settings.contracts_path
    if not directory.exists():
        return []
    return sorted(
        [p for p in directory.iterdir() if p.is_file() and p.suffix.lower() in {".pdf", ".txt"}]
    )


def load_contract_index(contracts_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load machine-readable contract_index.json metadata."""
    directory = contracts_dir or settings.contracts_path
    data = load_json_file(directory / "contract_index.json")
    return data if isinstance(data, list) else []


def load_purchase_orders(data_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load active purchase orders from data/purchase_orders.json."""
    directory = data_dir or settings.data_path
    data = load_json_file(directory / "purchase_orders.json")
    if isinstance(data, dict) and "purchase_orders" in data:
        return data["purchase_orders"]
    return data if isinstance(data, list) else []


def load_suppliers(data_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load supplier catalog from data/suppliers.json."""
    directory = data_dir or settings.data_path
    data = load_json_file(directory / "suppliers.json")
    if isinstance(data, dict) and "vendors" in data:
        return data["vendors"]
    return data if isinstance(data, list) else []


def load_inventory(data_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load warehouse inventory from data/inventory.json."""
    directory = data_dir or settings.data_path
    data = load_json_file(directory / "inventory.json")
    return data if isinstance(data, list) else []


def load_scenarios(scenarios_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load the 8 disruption scenarios from data/scenarios/disruption_scenarios.json."""
    directory = scenarios_dir or settings.scenarios_path
    data = load_json_file(directory / "disruption_scenarios.json")
    return data if isinstance(data, list) else []


def load_ground_truth(evals_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Load evaluation ground truth from data/evals/ground_truth.json."""
    directory = evals_dir or settings.evals_path
    data = load_json_file(directory / "ground_truth.json")
    return data if isinstance(data, list) else []


# Backward-compatible aliases
load_sample_orders = load_purchase_orders
load_sample_vendors = load_suppliers
