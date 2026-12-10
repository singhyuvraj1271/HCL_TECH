"""Explainable backup supplier selection supporting single-vendor and lowest-cost 2-vendor splits."""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from itertools import combinations
from typing import Any, Dict, List, Optional, Tuple

from supplyguard.config import settings
from supplyguard.schemas import RecommendedPlan, RejectedVendor, VendorAllocation

TWO_PLACES = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _days_remaining(required_by: str, incident_date_str: Optional[str] = None) -> int:
    """Calculate calendar days remaining between incident_date and PO required_by date."""
    ref_str = incident_date_str or settings.incident_date
    ref_date = date.fromisoformat(ref_str)
    req_date = date.fromisoformat(required_by)
    return (req_date - ref_date).days


def recommend_backup_suppliers(
    po: Dict[str, Any],
    suppliers: List[Dict[str, Any]],
    inventory_map: Optional[Dict[str, Dict[str, int]]] = None,
    incident_date: Optional[str] = None,
    required_by_override: Optional[str] = None,
    allow_split: bool = True,
) -> RecommendedPlan:
    """
    Evaluate all candidate backup suppliers for an affected PO and select the
    lowest-cost feasible plan meeting all hard constraints (active, product, MOQ, stock, deadline):
    - Evaluates single-vendor options (stock >= required_qty).
    - When `allow_split=True`, also evaluates all feasible 2-vendor splits (e.g. when the
      cheapest vendor lacks full stock) and chooses the lowest-cost overall plan
      (preferring single-vendor if total cost ties).
    - Otherwise returns strategy='NO_FEASIBLE_SUPPLIER' with explicit rejection reasons.
    """
    disrupted_supplier_id = str(po.get("supplier_id", "")).upper()
    product_id = str(po.get("product_id", "")).upper()
    required_qty = int(po.get("quantity", 0))
    original_po_value = Decimal(str(po.get("po_value_inr", "0.00")))
    required_by = required_by_override or str(po.get("required_by", ""))
    days_left = _days_remaining(required_by, incident_date) if required_by else 0

    feasible_vendors: List[Dict[str, Any]] = []
    rejected: List[RejectedVendor] = []

    for sup in suppliers:
        sid = str(sup.get("supplier_id", "")).upper()
        name = str(sup.get("name", sid))

        if sid == disrupted_supplier_id:
            continue

        if not sup.get("active", True):
            rejected.append(RejectedVendor(vendor_id=sid, vendor_name=name, reason="Supplier is inactive."))
            continue

        products = [str(p).upper() for p in sup.get("products", [])]
        if product_id not in products:
            rejected.append(
                RejectedVendor(vendor_id=sid, vendor_name=name, reason=f"Does not supply product {product_id}.")
            )
            continue

        lead_time = int(sup.get("lead_time_days", 999))
        if lead_time > days_left:
            rejected.append(
                RejectedVendor(
                    vendor_id=sid,
                    vendor_name=name,
                    reason=f"Lead time ({lead_time}d) exceeds deadline window ({days_left}d remaining until {required_by}).",
                )
            )
            continue

        if inventory_map and sid in inventory_map:
            stock = int(inventory_map[sid].get(product_id, 0))
        else:
            stock = int(sup.get("warehouse_stock", {}).get(product_id, 0))

        moq = int(sup.get("moq", {}).get(product_id, 1))
        unit_price = Decimal(str(sup.get("unit_prices_inr", {}).get(product_id, "0.00")))

        if stock < moq or stock <= 0:
            rejected.append(
                RejectedVendor(
                    vendor_id=sid,
                    vendor_name=name,
                    reason=f"Available stock ({stock}) is below MOQ ({moq}).",
                )
            )
            continue

        feasible_vendors.append(
            {
                "supplier_id": sid,
                "name": name,
                "stock": stock,
                "moq": moq,
                "unit_price": unit_price,
                "lead_time_days": lead_time,
            }
        )

    # 1. Best single-vendor plan
    best_single: Optional[Tuple[Decimal, int, List[VendorAllocation]]] = None
    for v in feasible_vendors:
        if v["stock"] >= required_qty and required_qty >= v["moq"]:
            ext_cost = _q2(v["unit_price"] * Decimal(required_qty))
            alloc = [
                VendorAllocation(
                    vendor_id=v["supplier_id"],
                    vendor_name=v["name"],
                    quantity=required_qty,
                    unit_price=v["unit_price"],
                    subtotal=ext_cost,
                    eta_days=v["lead_time_days"],
                )
            ]
            if best_single is None or (ext_cost, v["lead_time_days"]) < (best_single[0], best_single[1]):
                best_single = (ext_cost, v["lead_time_days"], alloc)

    # 2. Best 2-vendor split plan (when allow_split=True)
    best_split: Optional[Tuple[Decimal, int, List[VendorAllocation]]] = None
    if allow_split and len(feasible_vendors) >= 2:
        for v1, v2 in combinations(feasible_vendors, 2):
            if v1["stock"] + v2["stock"] < required_qty:
                continue

            cheaper, pricier = (v1, v2) if v1["unit_price"] <= v2["unit_price"] else (v2, v1)
            # Only split if cheaper vendor genuinely needs a second vendor (lacks full stock)
            if cheaper["stock"] >= required_qty:
                continue

            q_cheap = min(cheaper["stock"], required_qty - pricier["moq"])
            q_price = required_qty - q_cheap

            if q_cheap < cheaper["moq"] or q_price < pricier["moq"] or q_price > pricier["stock"]:
                continue

            cost_cheap = _q2(cheaper["unit_price"] * Decimal(q_cheap))
            cost_price = _q2(pricier["unit_price"] * Decimal(q_price))
            total_cost = _q2(cost_cheap + cost_price)
            max_eta = max(cheaper["lead_time_days"], pricier["lead_time_days"])

            allocs = [
                VendorAllocation(
                    vendor_id=cheaper["supplier_id"],
                    vendor_name=cheaper["name"],
                    quantity=q_cheap,
                    unit_price=cheaper["unit_price"],
                    subtotal=cost_cheap,
                    eta_days=cheaper["lead_time_days"],
                ),
                VendorAllocation(
                    vendor_id=pricier["supplier_id"],
                    vendor_name=pricier["name"],
                    quantity=q_price,
                    unit_price=pricier["unit_price"],
                    subtotal=cost_price,
                    eta_days=pricier["lead_time_days"],
                ),
            ]
            if best_split is None or (total_cost, max_eta) < (best_split[0], best_split[1]):
                best_split = (total_cost, max_eta, allocs)

    # 3. Pick lowest-cost overall plan (prefer single-vendor on cost tie)
    chosen: Optional[Tuple[Decimal, int, List[VendorAllocation]]] = None
    is_split = False
    if best_single and best_split:
        if best_split[0] < best_single[0]:
            chosen = best_split
            is_split = True
        else:
            chosen = best_single
    elif best_single:
        chosen = best_single
    elif best_split:
        chosen = best_split
        is_split = True

    if chosen is not None:
        total_cost, max_eta, allocs = chosen
        chosen_ids = {a.vendor_id for a in allocs}

        for v in feasible_vendors:
            if v["supplier_id"] not in chosen_ids:
                if v["stock"] < required_qty:
                    reason = (
                        f"Insufficient single-vendor stock ({v['stock']} available < {required_qty} required) "
                        f"and not part of the lowest-cost plan."
                    )
                else:
                    v_cost = _q2(v["unit_price"] * Decimal(required_qty))
                    reason = f"Higher total cost (INR {v_cost} @ INR {v['unit_price']}/unit vs selected INR {total_cost})."
                rejected.append(RejectedVendor(vendor_id=v["supplier_id"], vendor_name=v["name"], reason=reason))

        extra_cost = _q2(max(Decimal("0.00"), total_cost - original_po_value))
        if is_split:
            summary_parts = ", ".join(
                f"{a.vendor_name} ({a.vendor_id}): {a.quantity} units @ INR {a.unit_price} ({a.eta_days}d)"
                for a in allocs
            )
            reasoning = (
                f"Lowest-cost vendor lacked full {required_qty} units in stock. Selected lowest-cost feasible "
                f"2-vendor split: {summary_parts}. Max ETA {max_eta}d (within {days_left}d deadline); "
                f"incremental premium INR {extra_cost}."
            )
        else:
            a = allocs[0]
            reasoning = (
                f"Selected {a.vendor_name} ({a.vendor_id}) as lowest-cost feasible single backup vendor: "
                f"supplies full {required_qty} units of {product_id} in {a.eta_days}d "
                f"(within {days_left}d deadline) at INR {a.unit_price}/unit "
                f"(incremental premium INR {extra_cost})."
            )

        return RecommendedPlan(
            strategy="RECOMMENDED",
            allocations=allocs,
            extra_cost=extra_cost,
            estimated_arrival_days=max_eta,
            meets_deadline=True,
            reasoning=reasoning,
            rejected_vendors=rejected,
        )

    # 4. No feasible supplier found
    for v in feasible_vendors:
        rejected.append(
            RejectedVendor(
                vendor_id=v["supplier_id"],
                vendor_name=v["name"],
                reason=(
                    f"Insufficient single-vendor stock ({v['stock']} available < {required_qty} required)"
                    + (" and no valid 2-vendor split met constraints." if allow_split else ".")
                ),
            )
        )

    return RecommendedPlan(
        strategy="NO_FEASIBLE_SUPPLIER",
        allocations=[],
        extra_cost=Decimal("0.00"),
        estimated_arrival_days=None,
        meets_deadline=False,
        reasoning=(
            f"No feasible backup supplier (or 2-vendor split) can deliver {required_qty} units of "
            f"{product_id} within {days_left}d (required by {required_by})."
        ),
        rejected_vendors=rejected,
    )
