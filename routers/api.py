import hashlib, hmac, json, os, uuid
from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from adapters import store
from orchestration.workflow import run
from services.extraction import read_doc

router = APIRouter()

@router.post("/api/v1/incidents/ingest")
async def ingest(orders: str=Form(...), text: str=Form(""), files: list[UploadFile]=File(default=[]),
                 idempotency_key: str=Header(...)):
    raw = [(f.filename, await f.read()) for f in files]
    if text: raw.append(("notice.txt", text.encode()))
    if not raw: raise HTTPException(422,"Provide text or files")
    h = hashlib.sha256(orders.encode()+b"".join(hashlib.sha256(b).digest() for _,b in raw)).hexdigest()
    iid = str(uuid.uuid4())
    old = store.reserve(iid, idempotency_key, h)
    if old:
        if old[0]!=h: raise HTTPException(409,"Idempotency-Key reused with a different payload")
        if not old[1]: raise HTTPException(409,"Request still processing")
        return json.loads(old[1])["report"]
    try:
        report, extraction = await run(iid, [(n,read_doc(n,b)) for n,b in raw], json.loads(orders))
        store.save(iid, {"report":report,"extraction":extraction})
        return report
    except RuntimeError as e:
        store.release(iid); raise HTTPException(503,str(e))
    except Exception as e:
        store.release(iid); raise HTTPException(422,f"Could not process incident: {e!r}")

@router.get("/api/v1/incidents/{incident_id}")
async def get(incident_id: str):
    s = store.load(incident_id)
    if not s: raise HTTPException(404,"Incident not found")
    return s["report"]

@router.post("/api/v1/incidents/{incident_id}/approve")
async def approve(incident_id: str, x_api_key: str=Header("")):
    key = os.getenv("API_KEY","dev-secret")
    if not hmac.compare_digest(x_api_key.encode(), key.encode()): raise HTTPException(401,"Bad X-API-Key")
    s = store.load(incident_id)
    if not s: raise HTTPException(404,"Incident not found")
    if s["report"]["status"]!="PAUSED_HITL_REQUIRED": raise HTTPException(409,"Incident is not paused")
    s["report"]["status"]="COMPLETED"           # resume from saved state: no extraction, no LLM
    s["report"]["recommended_plan"]["approved"]=True
    store.save(incident_id, s)
    return s["report"]

@router.get("/health")
async def health():
    with store.db() as c: c.execute("SELECT 1")
    return {"status":"ok","database":"ready","contracts":len(os.listdir("data/contracts"))}
