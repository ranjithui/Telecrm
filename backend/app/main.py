from fastapi import FastAPI

from .routers import admin, app_api, auth, calls, followups, imports, leads

app = FastAPI(title="CUG CRM API", version="0.1.0")

# The web CRM calls these through its own /api path, so the browser only ever talks to one site.
for r in (auth.router, admin.router, leads.router, followups.router, imports.router, calls.router,
          app_api.router):
    app.include_router(r, prefix="/api")


@app.get("/api/health")
def health():
    return {"ok": True}
