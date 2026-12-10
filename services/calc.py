"""Deterministic money maths and supplier selection. No LLM."""
from datetime import date, timedelta
from decimal import Decimal as D, ROUND_HALF_UP
from itertools import combinations

def money(x): return D(x).quantize(D("0.01"), ROUND_HALF_UP)

def penalty(order_value, delay_days, terms, force_majeure):
    if force_majeure: return money(0)
    days = max(0, delay_days - terms["grace_days"])
    value = D(str(order_value))
    daily = value*D(terms["rate_pct"])/100 if terms["rate_pct"] else D(terms["flat_per_day"] or 0)
    total = daily*days
    if terms["cap_pct"]: total = min(total, value*D(terms["cap_pct"])/100)
    return money(total)

def choose(vendors, po, as_of, deadline):
    """Cheapest single vendor with full stock; otherwise cheapest feasible two-vendor split."""
    qty = po["quantity"]
    ok = sorted((v for v in vendors if v["product"]==po["product"] and v["supplier_id"]!=po["supplier_id"]
                 and v["available"]>0 and as_of+timedelta(v["lead_days"])<=deadline),
                key=lambda v:(D(str(v["unit_price"])), v["lead_days"]))
    groups = [[v] for v in ok if v["available"]>=qty][:1]
    if not groups: groups = [list(p) for p in combinations(ok,2) if p[0]["available"]+p[1]["available"]>=qty]
    plans = []
    for g in groups:
        left, alloc = qty, []
        for v in g:
            n = min(left, v["available"]); left -= n
            if n: alloc.append({"po_id":po["po_id"],"vendor_id":v["supplier_id"],"quantity":n,
                "cost":money(n*D(str(v["unit_price"]))),"arrival_date":str(as_of+timedelta(v["lead_days"]))})
        plans.append(alloc)
    return min(plans, key=lambda a:sum(x["cost"] for x in a), default=None)
