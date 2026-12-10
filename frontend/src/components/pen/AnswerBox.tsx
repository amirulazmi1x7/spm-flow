// The student's answer (read-only) with the marker's quotes drawn on it: a yellow highlight for
// an earned point, a red wavy underline for a close one (or a miss that quotes the answer), and
// for a misspelling the underline plus the right spelling in pen. DESIGN.md §4.3,
// docs/plans/redesign-results.md. Matching is shared with AnswerHighlight (Point detail), so an
// answer is highlighted the same way on every screen.
import { useMemo } from "react";
import type { ReactNode } from "react";
import type { Schemas } from "../../api/client";
import { findQuote, normalise } from "../AnswerHighlight";

type Point = Schemas["PointResult"];
export type QuoteKind = "mark" | "wavy" | "spelling";
export type Highlight = { start: number; end: number; kind: QuoteKind; point: Point };

/** How a point's quote is drawn: by issue first (a misspelling, any verdict), then by verdict. */
export function quoteKind(point: Point): QuoteKind {
  if (point.issue === "misspelled_key_term" && point.intended_term) return "spelling";
  return point.verdict === "hit" ? "mark" : "wavy";
}

/** Non-overlapping ranges (original indices) for every point whose quote is found in `body`,
 * sorted by start. Where two overlap, the earlier-starting one wins (as in AnswerHighlight). */
export function findHighlights(body: string, points: Point[]): Highlight[] {
  const normBody = normalise(body);
  const found: Highlight[] = [];
  for (const point of points) {
    if (!point.quote || !point.quote.trim()) continue;
    const r = findQuote(normBody, point.quote);
    if (r) found.push({ ...r, kind: quoteKind(point), point });
  }
  found.sort((a, b) => a.start - b.start);
  const kept: Highlight[] = [];
  for (const h of found) {
    if (kept.every((k) => h.end <= k.start || h.start >= k.end)) kept.push(h);
  }
  return kept;
}

/** One quote drawn in its style (also used for "you wrote …" in the point rows). */
export function QuoteText({ kind, children }: { kind: QuoteKind; children: ReactNode }) {
  return kind === "mark" ? <mark className="hl">{children}</mark> : <span className="pen-wavy">{children}</span>;
}

export function AnswerBox({ body, points }: { body: string; points: Point[] }) {
  const ranges = useMemo(() => findHighlights(body, points), [body, points]);
  const parts: ReactNode[] = [];
  let at = 0;
  ranges.forEach((r, i) => {
    if (r.start > at) parts.push(body.slice(at, r.start));
    parts.push(
      <QuoteText key={`q${i}`} kind={r.kind}>
        {body.slice(r.start, r.end)}
      </QuoteText>,
    );
    if (r.kind === "spelling") {
      parts.push(
        <span key={`n${i}`} className="pen-note" aria-hidden="true">
          {" "}→ {r.point.intended_term}
        </span>,
      );
    }
    at = r.end;
  });
  if (at < body.length) parts.push(body.slice(at));
  const underlined = ranges.some((r) => r.kind !== "mark");
  return <p className={`answer-box${underlined ? " underlined" : ""}`}>{parts}</p>;
}
