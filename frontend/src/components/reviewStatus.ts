// How a review request's status is shown, on the student's and the teacher's screens alike.

export const REVIEW_STATUS = {
  waiting: { label: "Waiting", pill: "pill info" },
  awarded: { label: "Awarded", pill: "pill ok" },
  kept: { label: "Kept", pill: "pill" },
} as const;
