// Load and scroll motion (DESIGN.md §6.1; plan: docs/plans/redesign-scroll.md).
//
// Elements inside `root` marked data-reveal / data-line / data-draw are "armed"
// (hidden by CSS) on the first render where `ready` is true, then shown once with data-in:
// those also marked data-onload two frames later, the rest when they scroll into view.
// Anything mounted later is never armed, so it appears immediately. Does nothing unless
// <html> has the `motion` class (added in main.tsx unless reduced motion is on).
import { useLayoutEffect, useRef } from "react";
import type { CSSProperties, RefObject } from "react";

const SEL = "[data-reveal], [data-line], [data-draw]";

export function motionOn(): boolean {
  return document.documentElement.classList.contains("motion");
}

/** `style` for a per-element delay, e.g. `style={delay(70 * i)}`. */
export function delay(ms: number): CSSProperties {
  return { "--d": `${ms}ms` } as CSSProperties;
}

export function useReveal(root: RefObject<HTMLElement | null>, ready: boolean): void {
  const ran = useRef(false);
  useLayoutEffect(() => {
    const el = root.current;
    if (!ready || !el || !motionOn()) return;
    if (!ran.current) {
      el.querySelectorAll(SEL).forEach((n) => {
        if (!n.hasAttribute("data-in")) n.setAttribute("data-armed", "");
      });
      ran.current = true;
    }
    // StrictMode runs this twice: the second run re-observes whatever isn't shown yet.
    const pending = Array.from(el.querySelectorAll("[data-armed]:not([data-in])"));
    const show = (n: Element) => n.setAttribute("data-in", "");
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (e.isIntersecting) {
            show(e.target);
            io.unobserve(e.target);
          }
        }
      },
      { threshold: 0, rootMargin: "0px 0px -15% 0px" },
    );
    pending.filter((n) => !n.hasAttribute("data-onload")).forEach((n) => io.observe(n));
    // Load effects: two frames so the hidden state is painted first, then the transition runs.
    let r2 = 0;
    const r1 = requestAnimationFrame(() => {
      r2 = requestAnimationFrame(() => pending.filter((n) => n.hasAttribute("data-onload")).forEach(show));
    });
    return () => {
      io.disconnect();
      cancelAnimationFrame(r1);
      cancelAnimationFrame(r2);
    };
  }, [ready, root]);
}
