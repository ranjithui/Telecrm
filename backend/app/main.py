import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .routers import admin, app_api, auth, calls, dashboard, followups, imports, leads, pipeline, reports, sources, visits

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Tests run the rules directly instead of on a timer.
    if os.environ.get("RULES_DISABLED") != "1":
        from .db import SessionLocal
        from .services.rules import start_background

        start_background(SessionLocal)
    yield


app = FastAPI(title="CUG CRM API", version="0.1.0", lifespan=lifespan)

# The web CRM calls these through its own /api path, so the browser only ever talks to one site.
for r in (auth.router, admin.router, leads.router, followups.router, imports.router, calls.router,
          app_api.router, dashboard.router, visits.router, pipeline.router, reports.router, sources.router):
    app.include_router(r, prefix="/api")


@app.get("/api/health")
def health():
    return {"ok": True}
