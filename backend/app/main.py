"""FastAPI app: mounts every feature's router under /api.

Run with `uvicorn app.main:app`. Each feature module exposes a `router`;
add it to FEATURE_ROUTERS below when the module has routes.
"""

from fastapi import APIRouter, FastAPI

from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.health import router as health_router

FEATURE_ROUTERS: list[APIRouter] = []


def create_app() -> FastAPI:
    get_settings()  # validate settings now, so a bad config fails at startup, not on first request
    app = FastAPI(
        title="SPM Flow API",
        version="0.1.0",
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
    )
    register_error_handlers(app)

    api = APIRouter(prefix="/api")
    api.include_router(health_router)
    for router in FEATURE_ROUTERS:
        api.include_router(router)
    app.include_router(api)
    return app


app = create_app()
