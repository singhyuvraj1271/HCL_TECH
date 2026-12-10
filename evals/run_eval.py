import json, os, sys, tempfile, uuid
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; os.chdir(ROOT); sys.path.insert(0,str(ROOT))
os.environ["DB_PATH"] = tempfile.mktemp()
from fastapi.testclient import TestClient
from main import app
from adapters import store
from services.extraction import read_doc
c = TestClient(app); orders = Path("data/orders.json").read_text()
tp=fp=fn=cok=ctot=fails=0; lat=[]; cost=0
for k in json.load(open("evals/cases.json")):
    files=[("files",(f"n{i}.txt",t.encode())) for i,t in enumerate(k["notes"])]
    post=lambda key:c.post("/api/v1/incidents/ingest",data={"orders":orders},files=files,headers={"Idempotency-Key":key})
    key=str(uuid.uuid4()); r=post(key).json()
    got_delay=store.load(r["incident_id"])["extraction"]["delay_days"]
    got={("po",p) for p in r["affected_pos"]}|{("delay",got_delay)}
    exp={("po",p) for p in k["pos"]}|{("delay",k["delay"])}
    tp+=len(got&exp); fp+=len(got-exp); fn+=len(exp-got)
    for x in r["citations"]:
        doc=Path("data/contracts")/x["doc_name"]
        ctot+=1; cok+=x["quote"] in " ".join(read_doc(doc.name,doc.read_bytes()).split())
    ok = r["financial_breakdown"]["base_penalty"]==k["penalty"] and r["status"]==k["status"] and post(key).json()["incident_id"]==r["incident_id"]
    if r["status"]=="PAUSED_HITL_REQUIRED":
        url=f"/api/v1/incidents/{r['incident_id']}/approve"
        ok = ok and c.post(url).status_code==401 and c.post(url,headers={"X-API-Key":os.getenv("API_KEY","dev-secret")}).json()["status"]=="COMPLETED"
    fails+=not ok; print(f"{'PASS' if ok else 'FAIL'} {k['id']}")
    lat.append(r["metrics"]["latency_ms"]/1000); cost+=r["metrics"]["estimated_cost_usd"]
print("======= SUPPLYGUARD EVALUATION RESULTS =======")
print(f"Citation Accuracy: {100*cok/max(ctot,1):.1f}%\nExtraction Match (F1): {2*tp/(2*tp+fp+fn):.2f}")
print(f"p95 Latency: {sorted(lat)[-1]:.2f}s\nAverage Cost per Incident: ${cost/len(lat):.4f}")
sys.exit(1 if fails else 0)
