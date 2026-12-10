import asyncio, json, os
from pathlib import Path
import httpx

async def get_vendors(retries=3):
    """HTTP ERP if ERP_URL is set, else local JSON. Retries timeouts and 5xx with backoff."""
    url = os.getenv("ERP_URL")
    for i in range(retries):
        try:
            if not url: return json.loads(Path("data/vendors.json").read_text())
            async with httpx.AsyncClient(timeout=3) as c:
                r = await c.get(url); r.raise_for_status(); return r.json()
        except (httpx.HTTPError, ValueError) as e:
            if i == retries-1: raise RuntimeError(f"ERP unavailable after {retries} attempts: {e}")
            await asyncio.sleep(0.5*2**i)
