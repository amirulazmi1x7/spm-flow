// A teacher who registered but hasn't been approved by an admin yet.
import { Navigate, useNavigate } from "react-router";
import { HOME_BY_ROLE } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { FullPageMessage } from "../auth/RequireRole";

export default function Pending() {
  const { state, signOut } = useAuth();
  const navigate = useNavigate();

  if (state.status === "loading") return <FullPageMessage>Loading…</FullPageMessage>;
  if (state.status === "signed-out") return <Navigate to="/signin" replace />;
  const { user } = state;
  if (!(user.role === "teacher" && !user.approved)) return <Navigate to={HOME_BY_ROLE[user.role]} replace />;

  return (
    <div className="center-page">
      <div className="signin-card">
        <img className="signin-logo" src="/brand/spm-flow-logo.svg" alt="SPM Flow" />
        <h1 className="signin-h1">Waiting for approval</h1>
        <p className="signin-tagline">
          Your teacher account <b>{user.email}</b> is waiting for an admin to approve it. You can sign in again once it
          has been approved.
        </p>
        <button
          type="button"
          className="btn quiet"
          onClick={async () => {
            await signOut().catch(() => undefined);
            navigate("/signin", { replace: true });
          }}
        >
          Sign out
        </button>
      </div>
    </div>
  );
}
