"""Async Mock ERP client with graceful retry handling for timeouts and HTTP 503 errors."""

import asyncio
from typing import Any, Callable, Dict, List, Optional

from supplyguard.adapters.sample_loader import (
    load_inventory,
    load_purchase_orders,
    load_suppliers,
)


class ERPServiceUnavailableError(Exception):
    """Raised when the ERP service returns HTTP 503 Service Unavailable."""

    def __init__(self, message: str = "Mock ERP returned HTTP 503 Service Unavailable"):
        super().__init__(message)
        self.status_code = 503


class ERPTimeoutError(TimeoutError):
    """Raised when the ERP service times out."""


class MockERPClient:
    """
    Lightweight async client wrapping the local ERP JSON datasets.
    Supports configurable transient failures (503 / timeout) to verify production guardrails.
    """

    def __init__(
        self,
        max_retries: int = 3,
        base_backoff_seconds: float = 0.05,
        simulate_503_count: int = 0,
        simulate_timeout_count: int = 0,
    ) -> None:
        self.max_retries = max_retries
        self.base_backoff_seconds = base_backoff_seconds
        self._remaining_503 = simulate_503_count
        self._remaining_timeouts = simulate_timeout_count
        self.attempts_made = 0

    async def _execute_with_retry(self, operation_name: str, fn: Callable[[], Any]) -> Any:
        """Execute an ERP call with exponential backoff on HTTP 503 and timeout errors."""
        last_error: Optional[Exception] = None

        for attempt in range(1, self.max_retries + 1):
            self.attempts_made += 1
            try:
                if self._remaining_timeouts > 0:
                    self._remaining_timeouts -= 1
                    raise ERPTimeoutError(f"ERP timeout during {operation_name} (attempt {attempt})")
                if self._remaining_503 > 0:
                    self._remaining_503 -= 1
                    raise ERPServiceUnavailableError(
                        f"ERP HTTP 503 during {operation_name} (attempt {attempt})"
                    )
                return fn()
            except (ERPServiceUnavailableError, ERPTimeoutError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(self.base_backoff_seconds * (2 ** (attempt - 1)))
                else:
                    raise RuntimeError(
                        f"ERP call '{operation_name}' failed after {self.max_retries} attempts: {exc}"
                    ) from last_error

    async def get_purchase_orders(
        self, override_orders: Optional[List[Dict[str, Any]]] = None
    ) -> List[Dict[str, Any]]:
        """Fetch active purchase orders (using caller-supplied orders JSON if provided)."""
        if override_orders is not None:
            return await self._execute_with_retry("get_purchase_orders", lambda: override_orders)
        return await self._execute_with_retry("get_purchase_orders", load_purchase_orders)

    async def get_suppliers(self) -> List[Dict[str, Any]]:
        """Fetch backup supplier catalog."""
        return await self._execute_with_retry("get_suppliers", load_suppliers)

    async def get_inventory_map(self) -> Dict[str, Dict[str, int]]:
        """Fetch warehouse inventory indexed by supplier_id -> {product_id: stock}."""
        rows = await self._execute_with_retry("get_inventory", load_inventory)
        return {
            str(row["supplier_id"]).upper(): {
                str(k).upper(): int(v) for k, v in row.get("stock", {}).items()
            }
            for row in rows
            if "supplier_id" in row
        }
