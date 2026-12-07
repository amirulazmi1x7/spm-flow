// Labels shared by the teacher's review screens (docs/plans/teacher-review.md).
import type { Schemas } from "../../api/client";

/** "SPM Flow demo 2026 · 1b P2" */
export function pointName(p: Schemas["ReviewedPoint"]): string {
  return `${p.paper.source} ${p.paper.year} · ${p.question_number}${p.sub_question_label} ${p.code}`;
}

/** The AI's verdict on the reviewed point, as the queue shows it. */
export function aiVerdictLabel(i: { ai_verdict: Schemas["ReviewQueueItem"]["ai_verdict"]; ai_awarded: boolean }): string {
  if (i.ai_verdict === "hit") return i.ai_awarded ? "Correct" : "Correct, not counted";
  return i.ai_verdict === "close" ? "Close, not awarded" : "Missing";
}
