from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app.api.routes.analytics import router as analytics_router
from app.api.routes.indexing import router as indexing_router
from app.api.routes.intelligence import router as intelligence_router
from app.api.routes.projects import router as projects_router
from app.api.routes.repositories import router as repositories_router
from app.api.routes.runs import router as runs_router
from app.api.routes.search import router as search_router
from app.api.routes.tasks import router as tasks_router
from app.api.security import check_request
from app.config import get_settings
from app.database import SessionLocal
from app.services import report_service
from app.services.run_service import recover_interrupted

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    with SessionLocal() as db:
        recover_interrupted(db)
        report_service.recover_interrupted(db)
    yield


app = FastAPI(title=settings.app_name, version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def protect(request: Request, call_next):
    refusal = check_request(
        request.method,
        request.url.path,
        request.headers,
        settings.devresearch_api_key,
    )

    if refusal:
        return JSONResponse({"detail": refusal[1]}, status_code=refusal[0])

    return await call_next(request)


# Blocks DNS-rebinding attacks against a locally running server.
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[h.strip() for h in settings.allowed_hosts.split(",")],
)

for router in (
    projects_router,
    repositories_router,
    indexing_router,
    search_router,
    tasks_router,
    runs_router,
    analytics_router,
    intelligence_router,
):
    app.include_router(router)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": settings.app_name}


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    return FileResponse(
        Path(__file__).parent / "static" / "index.html",
        headers={"X-Frame-Options": "DENY"},
    )
