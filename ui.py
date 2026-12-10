import json, os, uuid, httpx, streamlit as st
API = os.getenv("API_URL","http://localhost:8000")
st.title("SupplyGuard")
orders = st.text_area("Orders JSON", open("data/orders.json").read(), height=200)
text = st.text_area("Notice text (first lines: Source: ... / Date: ...)")
files = st.file_uploader("Notice PDFs / text", accept_multiple_files=True)
if st.button("Analyse"):
    r = httpx.post(f"{API}/api/v1/incidents/ingest", data={"orders":orders,"text":text},
        files=[("files",(f.name,f.getvalue())) for f in files], headers={"Idempotency-Key":str(uuid.uuid4())}, timeout=120)
    if r.is_success: st.session_state.r = r.json()
    else: st.error(r.text)
if r := st.session_state.get("r"):
    st.subheader(r["status"])
    a,b,c = st.columns(3)
    a.metric("Exposure", r["financial_breakdown"]["total_exposure"]); b.metric("Confidence", r["confidence_score"]); c.metric("Affected POs", len(r["affected_pos"]))
    st.write("**Plan**"); st.dataframe(r["recommended_plan"]["allocations"])
    st.write("**Alerts**"); st.json(r["conflict_alerts"])
    st.write("**Citations**")
    for x in r["citations"]: st.info(f"{x['doc_name']} §{x['section']}: {x['quote']}")
    with st.expander("Full report"): st.json(r)
    if r["status"]=="PAUSED_HITL_REQUIRED":
        key = st.text_input("API key", type="password")
        if st.button("Approve"):
            x = httpx.post(f"{API}/api/v1/incidents/{r['incident_id']}/approve", headers={"X-API-Key":key})
            if x.is_success: st.session_state.r = x.json(); st.rerun()
            else: st.error(x.text)
