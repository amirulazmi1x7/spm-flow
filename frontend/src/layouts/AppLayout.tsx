// The shared page frame: logo, the section's tabs, who is signed in, sign out.
// Each section (student, teacher, admin) passes its own tabs, and which of its
// pages use the full width (`wide`, e.g. the two-pane practice screen).
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { MouseEvent } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { motionOn } from "../components/motion/useReveal";
import { useAuth, useUser } from "../auth/AuthContext";

export interface Tab {
  to: string;
  label: string;
  /** Match the path exactly (for a section's index tab). */
  end?: boolean;
}

export function AppLayout({ tabs, wide }: { tabs: Tab[]; wide?: (pathname: string) => boolean }) {
  const user = useUser();
  const { pathname, search } = useLocation();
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

  // One sliding bar under the current tab. A click moves the bar and the label colours at once,
  // and the route changes when the slide ends (480ms), so the motion is seen before the page swaps.
  // On load, on resize, or when no tab was current before, the bar is placed without sliding.
  const navRef = useRef<HTMLElement>(null);
  const barRef = useRef<HTMLSpanElement>(null);
  const placed = useRef(false);
  const timer = useRef<number | undefined>(undefined);
  const [pending, setPending] = useState<string | null>(null);

  const placeBar = useCallback(
    (slide: boolean) => {
      const nav = navRef.current;
      const bar = barRef.current;
      if (!nav || !bar) return;
      const target = nav.querySelector<HTMLAnchorElement>(pending ? `a[data-to="${pending}"]` : "a.on");
      if (!target) {
        bar.style.opacity = "0";
        placed.current = false;
        return;
      }
      const jump = !slide || !placed.current || !motionOn();
      if (jump) bar.style.transition = "none";
      bar.style.width = `${target.offsetWidth}px`;
      bar.style.transform = `translateX(${target.offsetLeft}px)`;
      bar.style.opacity = "1";
      if (jump) {
        void bar.offsetWidth; // apply the jump before turning the transition back on
        bar.style.transition = "";
      }
      placed.current = true;
    },
    [pending],
  );

  useLayoutEffect(() => placeBar(true), [placeBar, pathname]);
  useEffect(() => setPending(null), [pathname]);
  // Resize and font load re-measure without sliding. Subscribed once (via a ref), so a click doesn't
  // re-subscribe: ResizeObserver fires on subscribe, and that jump would cut the slide short.
  const placeRef = useRef(placeBar);
  placeRef.current = placeBar;
  useEffect(() => {
    const nav = navRef.current;
    if (!nav) return;
    const ro = new ResizeObserver(() => placeRef.current(false));
    ro.observe(nav);
    document.fonts?.ready.then(() => placeRef.current(false));
    return () => ro.disconnect();
  }, []);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  function onTab(e: MouseEvent<HTMLAnchorElement>, to: string) {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; // new tab/window: let the browser do it
    e.preventDefault();
    if (pathname + search === to) return; // already here: nothing to do
    window.clearTimeout(timer.current);
    if (!motionOn()) {
      navigate(to);
      return;
    }
    setPending(to);
    timer.current = window.setTimeout(() => navigate(to), 480);
  }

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
          <nav className="tabs" aria-label="Sections" ref={navRef}>
            {tabs.map((t) => (
              <NavLink
                key={t.to}
                to={t.to}
                end={t.end}
                data-to={t.to}
                onClick={(e) => onTab(e, t.to)}
                className={({ isActive }) => ((pending ? pending === t.to : isActive) ? "on" : undefined)}
              >
                {t.label}
              </NavLink>
            ))}
            <span className="tabs-bar" ref={barRef} aria-hidden="true" />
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
