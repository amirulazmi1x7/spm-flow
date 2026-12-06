// How each verdict issue is worded to students. Shared by the Results and Summary screens.
import type { Schemas } from "../../api/client";

export type Issue = Schemas["PointResult"]["issue"];

/** Results screen: the long wording after a point's code ("P2 · not in your answer"). */
export const ISSUE_TITLE: Record<Issue, string> = {
  none: "",
  absent: "not in your answer",
  loose_wording: "close, not awarded: everyday wording",
  missing_qualifier: "close, not awarded: a key detail is missing",
  wrong_term: "wrong term",
  misspelled_key_term: "spelling, not awarded",
  incorrect: "incorrect",
  contradiction: "contradicts another part of your answer",
  rejected_wording: "the scheme rejects this wording",
};

/** Summary screen: a short label for counting ("Everyday wording (2)"). */
export const ISSUE_LABEL: Record<Issue, string> = {
  none: "",
  absent: "Missing point",
  loose_wording: "Everyday wording",
  missing_qualifier: "Missing detail",
  wrong_term: "Wrong term",
  misspelled_key_term: "Spelling",
  incorrect: "Incorrect",
  contradiction: "Contradiction",
  rejected_wording: "Rejected wording",
};

/** The summary sends issues as plain strings; unknown ones show as-is. */
export function issueLabel(issue: string): string {
  return (ISSUE_LABEL as Record<string, string>)[issue] || issue;
}
