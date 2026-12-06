"""FastAPI app: mounts every feature's router under /api.

Run with `uvicorn app.main:app`. Each feature module exposes a `router`;
add it to FEATURE_ROUTERS below when the module has routes.

The OpenAPI schema is the API contract. After changing a route or a schema,
run `python scripts/export_openapi.py` and commit `openapi.json`
(tests/test_openapi_snapshot.py fails until you do).
"""

from fastapi import APIRouter, FastAPI
from fastapi.routing import APIRoute

from app.ask.routes import router as ask_router
from app.auth.admin_routes import router as admin_users_router
from app.auth.routes import router as auth_router
from app.core.config import get_settings
from app.core.errors import register_error_handlers
from app.core.health import router as health_router
from app.core.schemas import ErrorResponse
from app.ingestion.routes import router as ingestion_router
from app.papers.routes import router as papers_router
from app.practice.routes import router as practice_router
from app.reviews.routes import router as reviews_router
from app.summary.routes import router as summary_router

FEATURE_ROUTERS: list[APIRouter] = [
    auth_router,
    admin_users_router,
    papers_router,
    practice_router,
    summary_router,
    reviews_router,
    ask_router,
    ingestion_router,
]

# Every feature route can answer with the shared error shape (core/errors.py).
ERROR_RESPONSES: dict[int | str, dict] = {
    code: {"model": ErrorResponse, "description": description}
    for code, description in [(401, "Not signed in"), (403, "Wrong role"),
                              (404, "Not found, or not yours"), (422, "Invalid request")]
}


def operation_id(route: APIRoute) -> str:
    """The route function's name, e.g. `list_papers`, so generated clients get readable names."""
    return route.name


def create_app() -> FastAPI:
    get_settings()  # validate settings now, so a bad config fails at startup, not on first request
    app = FastAPI(
        title="SPM Flow API",
        version="0.1.0",
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
        generate_unique_id_function=operation_id,
    )
    register_error_handlers(app)

    api = APIRouter(prefix="/api")
    api.include_router(health_router)
    for router in FEATURE_ROUTERS:
        api.include_router(router, responses=ERROR_RESPONSES)
    app.include_router(api)
    return app


app = create_app()
