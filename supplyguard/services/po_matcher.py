"""Deterministic Purchase Order matching module."""

from typing import Any, Dict, List, Optional


def match_affected_pos(
    purchase_orders: List[Dict[str, Any]],
    po_ids: Optional[List[str]] = None,
    supplier_id: Optional[str] = None,
    product_ids: Optional[List[str]] = None,
    only_open: bool = True,
) -> List[Dict[str, Any]]:
    """
    Identify affected Purchase Orders deterministically.

    Priority:
    1. If explicit `po_ids` are provided, match those POs (optionally filtering by status).
    2. Otherwise, match all POs belonging to `supplier_id` (and `product_ids` if provided).
    """
    candidates = [
        po
        for po in purchase_orders
        if (not only_open) or str(po.get("status", "OPEN")).upper() == "OPEN"
    ]

    if po_ids:
        target_ids = {pid.upper() for pid in po_ids}
        matched = [po for po in candidates if str(po.get("po_id", "")).upper() in target_ids]
        return matched

    if not supplier_id:
        return []

    target_supplier = supplier_id.upper()
    matched = [
        po for po in candidates if str(po.get("supplier_id", "")).upper() == target_supplier
    ]

    if product_ids:
        target_products = {p.upper() for p in product_ids}
        filtered = [
            po for po in matched if str(po.get("product_id", "")).upper() in target_products
        ]
        if filtered:
            return filtered

    return matched
