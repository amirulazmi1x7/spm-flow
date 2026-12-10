// A hand-drawn red pen mark: tick (earned), squiggle (close, not awarded), cross (missing).
// Paths from docs/mockups/html/DESIGN.md §4.4. Colour comes from CSS (`color: var(--pen)`).
export type Mark = "hit" | "close" | "miss";

const PATHS: Record<Mark, string[]> = {
  hit: ["M5 15 C8 17 10 20 11 22 C14 15 18 9 24 5"],
  close: ["M4 15 C7 9 10 9 13 14 C16 19 19 19 24 12"],
  miss: ["M7 7 C12 12 17 17 21 22", "M21 6 C16 12 11 17 7 22"],
};

/** With a `label` it is an image for screen readers; without one it is decoration. */
export function VerdictMark({ mark, size = 28, label }: { mark: Mark; size?: number; label?: string }) {
  return (
    <svg
      className="verdict-mark"
      width={size}
      height={size}
      viewBox="0 0 28 28"
      fill="none"
      stroke="currentColor"
      strokeWidth={2.6}
      strokeLinecap="round"
      strokeLinejoin="round"
      {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}
    >
      {PATHS[mark].map((d) => (
        <path key={d} d={d} />
      ))}
    </svg>
  );
}
