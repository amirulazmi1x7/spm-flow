// A score written in red pen (Caveat), e.g. "5/7", optionally with a hand-drawn circle around it.
// The visible text is hidden from screen readers; they hear "5 out of 7 marks". DESIGN.md §4.4.
// `draw`: the circle draws itself on load (DESIGN.md §6.1; docs/plans/redesign-scroll.md).
import { delay } from "../motion/useReveal";

export function PenScore({
  got,
  of,
  size,
  circled = false,
  draw = false,
  percent = false,
}: {
  got: number;
  of: number;
  size: "xl" | "lg" | "md" | "sm";
  circled?: boolean;
  draw?: boolean;
  /** Show got/of as a whole percentage, e.g. "74%" (My progress). */
  percent?: boolean;
}) {
  const pct = of > 0 ? Math.round((got / of) * 100) : 0;
  const drawProps = draw ? { "data-draw": "", "data-onload": "", style: delay(500) } : {};
  return (
    <p className={`pen-score ${size}${circled ? " circled" : ""}`}>
      <span aria-hidden="true">{percent ? `${pct}%` : `${got}/${of}`}</span>
      <span className="visually-hidden">
        {percent ? `${pct} percent, ` : ""}
        {got} out of {of} {percent ? "point" : "mark"}
        {of === 1 ? "" : "s"}
      </span>
      {circled && (
        <svg viewBox="0 0 120 60" preserveAspectRatio="none" aria-hidden="true" {...drawProps}>
          <path
            d="M62 4 C100 3 117 18 114 32 C111 50 80 57 52 56 C20 55 4 44 6 28 C8 13 30 5 70 7"
            fill="none"
            stroke="currentColor"
            strokeWidth={3}
            strokeLinecap="round"
            vectorEffect="non-scaling-stroke"
            pathLength={draw ? 1 : undefined}
          />
        </svg>
      )}
    </p>
  );
}
