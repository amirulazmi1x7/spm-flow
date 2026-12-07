"""Every route needs a signed-in user, except sign-in, register and health; /api/admin/* needs admin.

Admin routes live in four feature modules, so this checks the whole app
rather than trusting each router. (Spec: Roles and access control, tests.)
"""

from fastapi.routing import APIRoute

from app.core.deps import get_current_user
from app.main import create_app

# Paths relative to /api (FastAPI wraps included routers, so the /api prefix is not on the
# route objects this test walks; see walk_routes).
PUBLIC = {"/health", "/auth/login", "/auth/register"}
MIN_ROUTES = 40  # the app has 48 API routes; a walk that finds fewer has missed some


def calls(dependant) -> list:
    found = []
    for dep in dependant.dependencies:
        found.append(dep.call)
        found.extend(calls(dep))
    return found


def walk_routes(routes, prefix: str = "") -> list[APIRoute]:
    """Every APIRoute, including ones inside nested included routers.

    Since FastAPI 0.1xx, app.routes holds `_IncludedRouter` wrappers rather than the APIRoutes
    themselves, so a top-level isinstance check finds nothing and the test passed without
    checking any route.
    """
    found = []
    for route in routes:
        if isinstance(route, APIRoute):
            found.append(route)
        elif hasattr(route, "original_router"):
            found.extend(walk_routes(route.original_router.routes))
        elif hasattr(route, "routes"):
            found.extend(walk_routes(route.routes))
    return found


def api_routes() -> list[APIRoute]:
    routes = walk_routes(create_app().routes)
    assert len(routes) >= MIN_ROUTES, f"found only {len(routes)} routes; the walk is missing some"
    return routes


def test_route_walk_finds_the_public_routes():
    paths = {r.path for r in api_routes()}
    assert PUBLIC <= paths, f"public routes not found (renamed?): {PUBLIC - paths}"


def test_every_non_public_route_needs_a_signed_in_user():
    missing = [f"{sorted(r.methods)} {r.path}" for r in api_routes()
               if r.path not in PUBLIC and get_current_user not in calls(r.dependant)]
    assert missing == [], f"routes without get_current_user / require_role: {missing}"


def test_admin_routes_allow_only_admins():
    admin_routes = [r for r in api_routes() if r.path.startswith("/admin/")]
    assert admin_routes, "no /admin/ routes found; the check would be vacuous"
    for route in admin_routes:
        roles = [getattr(c, "allowed_roles", None) for c in calls(route.dependant)]
        assert frozenset({"admin"}) in roles, f"{route.path} must use require_role('admin')"
