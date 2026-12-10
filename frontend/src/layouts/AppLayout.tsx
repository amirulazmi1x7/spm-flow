// The shared page frame: logo, the section's tabs, who is signed in, sign out.
// Each section (student, teacher, admin) passes its own tabs, and which of its
// pages use the full width (`wide`, e.g. the two-pane practice screen).
import { useLayoutEffect, useRef } from "react";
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

  // The header's real height as --header-h on <html>, so a page can fill exactly the first
  // screen below it (Results hero; docs/plans/redesign-scroll.md). The header wraps on narrow windows.
  const headerRef = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const el = headerRef.current;
    if (!el) return;
    const set = () => document.documentElement.style.setProperty("--header-h", `${el.offsetHeight}px`);
    set();
    const ro = new ResizeObserver(set);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  async function handleSignOut() {
    await signOut().catch(() => undefined);
    navigate("/signin", { replace: true });
  }

  return (
    <>
      <header className="top" ref={headerRef}>
        <div className="top-inner">
          <NavLink className="logo" to="/">
            <img src="/brand/spm-flow-logo.svg" alt="SPM Flow" />
          </NavLink>
          <nav className="tabs" aria-label="Sections">
            {tabs.map((t) => (
              <NavLink key={t.to} to={t.to} end={t.end} className={({ isActive }) => (isActive ? "on" : undefined)}>
                {t.label}
              </NavLink>
            ))}
          </nav>
          <div className="who">
            <b>{user.email.split("@")[0]}</b>
            <span className="role"> / {user.role[0].toUpperCase() + user.role.slice(1)}</span>
            <button type="button" className="btn quiet sm" onClick={handleSignOut}>
              Sign out
            </button>
          </div>
        </div>
      </header>
      <main className={wide?.(pathname) ? "wide" : undefined}>
        <Outlet />
      </main>
    </>
  );
}
