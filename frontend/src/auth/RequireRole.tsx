// Role check on entry to a section (/student, /teacher, /admin).
// Signed out → sign-in (then back here). Wrong role → your own home.
// Teacher not yet approved → the waiting page.
import { Navigate, useLocation } from "react-router";
import type { ReactNode } from "react";
import { HOME_BY_ROLE } from "../api/client";
import type { Role } from "../api/client";
import { useAuth } from "./AuthContext";

export function RequireRole({ role, children }: { role: Role; children: ReactNode }) {
  const { state } = useAuth();
  const location = useLocation();

  if (state.status === "loading") return <FullPageMessage>Loading…</FullPageMessage>;
  if (state.status === "signed-out") {
    const next = encodeURIComponent(location.pathname + location.search);
    return <Navigate to={`/signin?next=${next}`} replace />;
  }
  const { user } = state;
  if (user.role === "teacher" && !user.approved) return <Navigate to="/pending" replace />;
  if (user.role !== role) return <Navigate to={HOME_BY_ROLE[user.role]} replace />;
  return <>{children}</>;
}

export function FullPageMessage({ children }: { children: ReactNode }) {
  return (
    <div className="center-page" role="status">
      <p className="sub">{children}</p>
    </div>
  );
}
