import os, time
from collections import Counter
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from adapters.erp import get_vendors
from schemas import MitigationReport, Status
from services import calc, extraction as ex

async def run(iid, docs, order):
    start, usage = time.perf_counter(), Counter()
    notes = [await ex.extract_notice(n,t,usage) for n,t in docs]
    conf, alerts = D("0.95"), []
    def alert(kind, detail, drop):
        nonlocal conf
        alerts.append({"type":kind, **detail}); conf -= D(drop)
    for n in notes:
        if n["injection"]: alert("prompt_injection",{"source":n["name"]},"0.20")
    rank = lambda n:(ex.AUTHORITY[n["source"]], n["date"])
    timed = sorted((n for n in notes if n["delay_days"] is not None), key=rank, reverse=True)
    if not timed: raise ValueError("No delay duration found in any notice")
    win = timed[0]
    if len({n["delay_days"] for n in timed}) > 1:
        alert("source_conflict",{"sources":[{k:n[k] for k in ("name","source","date","delay_days")} for n in timed],
              "resolution":f"Higher authority, then newer date: used {win['name']}"},"0.20")
    text = " ".join(n["text"] for n in notes)
    cause = win["cause"] or next((n["cause"] for n in notes if n["cause"]),None)

    def hit(p, keys): return any(str(p.get(k) or "\0").lower() in text for k in keys)
    pos = [p for p in order["purchase_orders"] if hit(p,("po_id","supplier_id","supplier_name","port"))]
    named = [p for p in pos if hit(p,("po_id","product"))]
    pos = named or pos
    if not pos: alert("no_affected_po",{},"0.30")

    vendors = [dict(v) for v in await get_vendors()]
    as_of = date.fromisoformat(order["as_of_date"])
    base, extra, spend, alloc, cites, calcs = D(0), D(0), D(0), [], [], []
    cache = {}
    for po in pos:
        sid = po["supplier_id"]
        path = Path("data/contracts")/f"{Path(sid).name}.pdf"
        if sid not in cache:
            cache[sid] = await ex.contract_terms(path,usage) if path.exists() else None
            if cache[sid]: cites += cache[sid]["citations"]
        t = cache[sid]
        if not t or not (t["rate_pct"] or t["flat_per_day"]):
            alert("missing_sla_clause",{"po_id":po["po_id"]},"0.30")
        else:
            fm = cause in t["fm_events"]
            if fm: alert("force_majeure_review",{"po_id":po["po_id"],"cause":cause},"0.15")
            p = calc.penalty(po["order_value"], win["delay_days"], t, fm)
            base += p
            calcs.append({"po_id":po["po_id"],"delay_days":win["delay_days"],"grace_days":t["grace_days"],
                          "rate_pct":t["rate_pct"],"flat_per_day":t["flat_per_day"],"cap_pct":t["cap_pct"],"penalty":p})
        deadline = date.fromisoformat(po.get("required_by") or po["expected_delivery_date"])
        a = calc.choose(vendors, po, as_of, deadline)
        if a is None:
            alert("no_feasible_backup",{"po_id":po["po_id"]},"0.20"); continue
        for x in a:   # consume stock so two POs cannot book the same units
            next(v for v in vendors if v["supplier_id"]==x["vendor_id"] and v["product"]==po["product"])["available"] -= x["quantity"]
        cost = sum(x["cost"] for x in a)
        spend += cost; extra += max(D(0), cost-D(str(po["order_value"]))); alloc += a

    backup = calc.money(spend if os.getenv("BACKUP_COST_MODE")=="total" else extra)
    total = calc.money(base+backup)
    conf = max(D(0),conf)
    limit = D("10000") if order.get("currency")=="USD" else D("850000")
    reasons = (["exposure_above_threshold"] if total>limit else []) + (["low_confidence"] if conf<D("0.85") else [])
    tokens = usage["prompt_tokens"]+usage["completion_tokens"]
    cost_usd = (usage["prompt_tokens"]*float(os.getenv("PRICE_IN_PER_M","0.15"))+usage["completion_tokens"]*float(os.getenv("PRICE_OUT_PER_M","0.60")))/1e6
    report = MitigationReport(incident_id=iid, status=Status.PAUSED if reasons else Status.COMPLETED,
        confidence_score=float(conf), affected_pos=[p["po_id"] for p in pos],
        financial_breakdown={"base_penalty":str(calc.money(base)),"backup_cost":str(backup),"total_exposure":str(total),
                             "currency":order.get("currency","INR"),"calculations":calcs},
        recommended_plan={"allocations":alloc,"extra_cost":str(calc.money(extra)),"hitl_reasons":reasons,
                          "strategy":"backup_sourcing" if alloc else "manual_escalation"},
        citations=cites, conflict_alerts=alerts,
        metrics={"latency_ms":round((time.perf_counter()-start)*1000),"total_tokens":tokens,
                 "estimated_cost_usd":cost_usd,"llm_errors":usage["llm_errors"]})
    extraction = {"delay_days":win["delay_days"],"cause":cause}
    return report.model_dump(mode="json"), extraction
