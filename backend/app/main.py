from fastapi import FastAPI

from app.api.routes.projects import router as projects_router
from app.api.routes.repositories import router as repositories_router
from app.config import get_settings

from app.api.routes.search import router as search_router

settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
)

app.include_router(projects_router)
app.include_router(repositories_router)


@app.get("/health")
def health_check() -> dict[str, str]:
    return {
        "status": "ok",
        "service": settings.app_name,
    }

app.include_router(search_router)