"""Every route needs a signed-in user, except sign-in, register and health; /api/admin/* needs admin.

Admin routes live in four feature modules, so this checks the whole app
rather than trusting each router. (Spec: Roles and access control, tests.)

Routers included through another router are wrapped by FastAPI, so `app.routes` alone shows only
a few entries. The routes are read through `effective_route_contexts`, and the count is checked
against the OpenAPI document, so this test cannot pass by finding no routes.
"""

from fastapi.routing import APIRoute

from app.core.deps import get_current_user
from app.main import create_app

PUBLIC = {"/api/health", "/api/auth/login", "/api/auth/register"}
MIN_ROUTES = 40  # guard against an incomplete or empty router walk


def calls(dependant) -> list:
    found = []
    for dep in dependant.dependencies:
        found.append(dep.call)
        found.extend(calls(dep))
    return found


def api_routes() -> list[tuple[str, APIRoute]]:
    """(effective path, route) for every /api route the app serves."""
    app = create_app()
    found: list[tuple[str, APIRoute]] = []
    for entry in app.router.routes:
        contexts = entry.effective_route_contexts() if hasattr(entry, "effective_route_contexts") else None
        if contexts is None:
            if isinstance(entry, APIRoute) and entry.path.startswith("/api"):
                found.append((entry.path, entry))
            continue
        for ctx in contexts:
            route = ctx.original_route
            if isinstance(route, APIRoute) and ctx.path.startswith("/api"):
                found.append((ctx.path, route))
    documented = sum(
        1
        for path, item in app.openapi()["paths"].items()
        if path.startswith("/api/")
        for method in item
        if method in {"get", "post", "put", "patch", "delete"}
    )
    assert len(found) >= MIN_ROUTES, f"found only {len(found)} routes; the walk is missing some"
    assert len(found) == documented, f"found {len(found)} routes, OpenAPI documents {documented}"
    return found


def test_route_walk_finds_the_public_routes():
    paths = {path for path, _route in api_routes()}
    assert PUBLIC <= paths, f"public routes not found (renamed?): {PUBLIC - paths}"


def test_every_non_public_route_needs_a_signed_in_user():
    missing = [
        f"{sorted(r.methods)} {path}"
        for path, r in api_routes()
        if path not in PUBLIC and get_current_user not in calls(r.dependant)
    ]
    assert missing == [], f"routes without get_current_user / require_role: {missing}"


def test_admin_routes_allow_only_admins():
    admin_routes = [(path, r) for path, r in api_routes() if path.startswith("/api/admin/")]
    assert admin_routes, "no /api/admin routes found"
    for path, route in admin_routes:
        roles = [getattr(c, "allowed_roles", None) for c in calls(route.dependant)]
        assert frozenset({"admin"}) in roles, f"{path} must use require_role('admin')"
