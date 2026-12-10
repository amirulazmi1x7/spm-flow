// The student's answer with the marker's quotes highlighted. Used by Point detail and the
// teacher's review screen (docs/plans/point-detail.md, docs/plans/teacher-review.md).
import { useMemo } from "react";
import type { ReactNode } from "react";

// Same normalising as the marker (backend/app/llm/text.py `normalise_spacing`): typographic quotes
// and dashes become plain, a no-break space becomes a space, and runs of whitespace become one space.
const TYPOGRAPHY: Record<string, string> = {
  "‘": "'",
  "’": "'",
  "“": '"',
  "”": '"',
  "–": "-",
  "—": "-",
  " ": " ",
};

/** The normalised text, and for each of its characters the index of the original character. */
export function normalise(text: string): { norm: string; index: number[] } {
  let norm = "";
  const index: number[] = [];
  let pendingSpace = -1;
  for (let i = 0; i < text.length; i++) {
    const ch = TYPOGRAPHY[text[i]] ?? text[i];
    if (/\s/.test(ch)) {
      if (pendingSpace === -1) pendingSpace = i;
      continue;
    }
    if (pendingSpace !== -1 && norm.length > 0) {
      norm += " ";
      index.push(pendingSpace);
    }
    pendingSpace = -1;
    norm += ch;
    index.push(i);
  }
  return { norm, index };
}

type Range = { start: number; end: number; current: boolean };

/** Where the quote is in `body` (original indices), or null. Must not start or end inside a word
 * (a letter or digit in any script, like the backend's `str.isalnum()`). Shared with Results. */
export function findQuote(body: { norm: string; index: number[] }, quote: string): { start: number; end: number } | null {
  const wanted = normalise(quote).norm;
  if (!wanted) return null;
  const isWord = (c: string | undefined) => c !== undefined && /[\p{L}\p{N}]/u.test(c);
  let at = body.norm.indexOf(wanted);
  while (at !== -1) {
    const end = at + wanted.length;
    const okStart = !(isWord(body.norm[at - 1]) && isWord(body.norm[at]));
    const okEnd = !(isWord(body.norm[end - 1]) && isWord(body.norm[end]));
    if (okStart && okEnd) return { start: body.index[at], end: body.index[end - 1] + 1 };
    at = body.norm.indexOf(wanted, at + 1);
  }
  return null;
}

export type Quote = { quote: string | null; current: boolean };

/** The answer with each quote marked; the `current` quote is `mark-this` and wins overlaps.
 * Callers memoise `quotes`: a fresh array every render would recompute the ranges each time. */
export function AnswerHighlight({ body, quotes }: { body: string; quotes: Quote[] }) {
  const ranges = useMemo(() => {
    const normBody = normalise(body);
    const found: Range[] = [];
    for (const q of quotes) {
      if (!q.quote) continue;
      const r = findQuote(normBody, q.quote);
      if (r) found.push({ ...r, current: q.current });
    }
    // The current range wins an overlap; otherwise the earlier-starting one does.
    found.sort((a, b) => Number(b.current) - Number(a.current) || a.start - b.start);
    const kept: Range[] = [];
    for (const r of found) {
      if (kept.every((k) => r.end <= k.start || r.start >= k.end)) kept.push(r);
    }
    return kept.sort((a, b) => a.start - b.start);
  }, [body, quotes]);

  const parts: ReactNode[] = [];
  let at = 0;
  ranges.forEach((r, i) => {
    if (r.start > at) parts.push(body.slice(at, r.start));
    parts.push(
      <mark key={i} className={r.current ? "mark-this" : undefined}>
        {body.slice(r.start, r.end)}
      </mark>,
    );
    at = r.end;
  });
  if (at < body.length) parts.push(body.slice(at));

  return <p className="answer-body">{parts}</p>;
}
