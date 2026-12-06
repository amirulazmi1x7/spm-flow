// The shared page frame: logo, the section's tabs, who is signed in, sign out.
// Each section (student, teacher, admin) passes its own tabs, and which of its
// pages use the full width (`wide`, e.g. the two-pane practice screen).
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { useAuth, useUser } from "../auth/AuthContext";

export interface Tab {
  to: string;
  label: string;
  /** Match the path exactly (for a section's index tab). */
  end?: boolean;
}

export function AppLayout({ tabs, wide }: { tabs: Tab[]; wide?: (pathname: string) => boolean }) {
  const user = useUser();
  const { pathname } = useLocation();
  const { signOut } = useAuth();
  const navigate = useNavigate();

  async function handleSignOut() {
    await signOut().catch(() => undefined);
    navigate("/signin", { replace: true });
  }

  return (
    <>
      <header className="top">
        <NavLink className="logo" to="/">
          SPM Flow <span>· Biology</span>
        </NavLink>
        <nav className="tabs" aria-label="Sections">
          {tabs.map((t) => (
            <NavLink key={t.to} to={t.to} end={t.end} className={({ isActive }) => (isActive ? "on" : undefined)}>
              {t.label}
            </NavLink>
          ))}
        </nav>
        <div className="who">
          <b>{user.email}</b> <span className={`role ${user.role}`}>{user.role}</span>
          <button type="button" className="btn quiet sm" onClick={handleSignOut}>
            Sign out
          </button>
        </div>
      </header>
      <main className={wide?.(pathname) ? "wide" : undefined}>
        <Outlet />
      </main>
    </>
  );
}
