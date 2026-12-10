from fastapi import FastAPI
from routers.api import router
app = FastAPI(title="SupplyGuard")
app.include_router(router)
