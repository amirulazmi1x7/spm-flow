"""Every route needs a signed-in user, except sign-in, register and health; /api/admin/* needs admin.

Admin routes live in four feature modules, so this checks the whole app
rather than trusting each router. (Spec: Roles and access control, tests.)
"""

from fastapi.routing import APIRoute

from app.core.deps import get_current_user
from app.main import create_app

PUBLIC = {"/api/health", "/api/auth/login", "/api/auth/register"}


def calls(dependant) -> list:
    found = []
    for dep in dependant.dependencies:
        found.append(dep.call)
        found.extend(calls(dep))
    return found


def api_routes() -> list[APIRoute]:
    return [r for r in create_app().routes if isinstance(r, APIRoute) and r.path.startswith("/api")]


def test_every_non_public_route_needs_a_signed_in_user():
    missing = [f"{sorted(r.methods)} {r.path}" for r in api_routes()
               if r.path not in PUBLIC and get_current_user not in calls(r.dependant)]
    assert missing == [], f"routes without get_current_user / require_role: {missing}"


def test_admin_routes_allow_only_admins():
    for route in api_routes():
        if route.path.startswith("/api/admin/"):
            roles = [getattr(c, "allowed_roles", None) for c in calls(route.dependant)]
            assert frozenset({"admin"}) in roles, f"{route.path} must use require_role('admin')"
