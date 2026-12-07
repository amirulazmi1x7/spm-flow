# Review requests: request a review and My review requests (screen 7, `frontend/`)

Status: design agreed Dec 6 (Amirul), goldfish-tested Dec 6 ("ready after small fixes", all
applied), not yet built. Owner: Amirul. Reviewer: Hazim (the `reviews/` backend this screen calls
is his). Frontend only: no backend change.

**Build on top of !37** (`frontend/feedback-wording`), or after it merges. !37 hides a miss's
`reason` until **Show the scheme point** on Results and Point detail; on `main` before !37 the why
card still shows it straight away, and decision 2 below assumes the !37 behaviour.

## Problem

A student who thinks the marker was wrong about one point has no way to say so yet. Results and
Point detail show a **Request teacher review** link, but it goes to a placeholder
(`/student/points/:verdictId/review`), and the **My review requests** nav link
(`/student/reviews`) is a placeholder too. The backend is already on `main`:

| Endpoint | What it does |
| --- | --- |
| `POST /api/verdicts/{verdict_id}/review-requests` body `{ reason }` | Creates the request. `reason` is 1–1000 characters (422 otherwise). **201** `ReviewRequestOut`. **409** `already_requested` ("You already asked a teacher to review this point."), **409** `already_awarded` ("You already have this point."), **404** `not_found` ("This point was not found.") for a missing or someone else's verdict. Teachers and admins get 403 |
| `GET /api/me/review-requests` | The student's requests, newest first, as `ReviewRequestOut[]` |

`ReviewRequestOut` = `{ id, verdict_id, point: { answer_id, paper: PaperRef, question_number,
sub_question_label, code }, reason, status: "waiting"|"kept"|"awarded", teacher_comment,
created_at, decided_at }`.

The result endpoint (`GET /api/answers/{answer_id}/result`) already gives every point a
`review: { review_request_id, status, teacher_comment, decided_at } | null` and a `counted`
flag (awarded by the AI, or by a teacher on review).

**Timestamps are UTC without an offset** (the backend stores naive UTC, e.g.
`"2026-12-06T02:52:00"`). `new Date()` would read them as local time, 8 hours off in Malaysia.
Parse with a helper that appends `Z` when the string has no offset:
`const utc = (s: string) => new Date(/[zZ]|[+-]\d\d:\d\d$/.test(s) ? s : s + "Z");`

## Decisions (agreed Dec 6)

1. **The request form lives on Point detail**, not on a page of its own. Point detail already
   loads the point, the answer and the quote; a separate page would have to find the answer from a
   verdict id alone, which no endpoint does. The placeholder route
   `/student/points/:verdictId/review` is removed; an old link to it gets the existing
   "Page not found" placeholder (accepted: the route never did anything).
2. **The form repeats nothing from the why card**: no scheme wording, no explanation, and no AI
   reason. On a miss the reason can give the answer away (Khayyum, !37), so it stays behind
   **Show the scheme point**; the form points there instead.
3. **My review requests** is a table at `/student/reviews`; each row links to that point's Point
   detail, which already shows the decision. No filters, no detail view, no "new decision" badge
   (the backend has no "seen" flag).
4. **One rule for when the request link shows**, on Results and Point detail:
   `!point.counted && !point.review`. This matches the backend, which refuses only a point the AI
   awarded or one that already has a request.

## Technical plan

### State (in `PointDetail`, the page component)

`PointDetail` owns three new pieces of state, and passes them down:

- `formOpen: boolean`: the request form is showing.
- `notice: { kind: "sent" } | { kind: "already"; message: string } | null`: a one-off line under
  the review status. Reset when the page remounts (a new point is a new `key`, so it is).
- `sending` stays inside the form.

`WhyCard` gets `onRequestReview()`, `formOpen` (hides its button while the form is open) and
`notice` (rendered right after `ReviewStatus`, see below). The form itself (`RequestReview`)
renders in `PointDetail`'s left column right after `WhyCard` and before "Your answer".

### Opening the form

- Point detail's why card: the existing **Request teacher review** `Link` becomes a
  `<button type="button" className="btn sm ghost">` (same look) with `ref` kept by `PointDetail`.
  Clicking it sets `formOpen`, then focuses the textarea.
- Results' **Request teacher review** link goes to
  `/student/answers/${answerId}/points/${point.verdict_id}?review=1`.
- Point detail reads `?review=1` (`useSearchParams`) once, after the result has loaded:
  - If the link would show (`!counted && !review`): open the form, scroll it into view
    (`scrollIntoView({ block: "start" })`) and focus the textarea.
  - In every case, remove `review` from the URL (`setParams(..., { replace: true })`), so a stale
    bookmark or going back doesn't reopen it.
- **Cancel** closes the form, clears its text and returns focus to the **Request teacher review**
  button.

### The form (`RequestReview` in `PointDetail.tsx`)

A `section.card.review-form` with `aria-labelledby="request-review"`, top to bottom:

1. `h2 id="request-review"` **Request a teacher review** (an `h2`, like the other cards in the
   left column).
2. One line: "A teacher will look at this point and decide whether to keep the mark or award it.
   Your mark stays the same until then."
3. Only on a **miss** whose reveal is still `idle` (the **Show the scheme point** button is on
   screen): a muted line "Want to compare with the scheme first? Use **Show the scheme point**
   above." Otherwise nothing extra.
4. `label htmlFor="review-reason"` **Why do you think you earned this point?** for a `textarea`
   (`id="review-reason"`, 4 rows, `maxLength={1000}`,
   `aria-describedby="review-help review-count"`), with the help text (`id="review-help"`)
   "Explain in a sentence or two. Teachers decide faster when they know what you meant." and a
   counter (`id="review-count"`) `n/1000`.
5. **Send to a teacher** (`btn`) and **Cancel** (`btn quiet`).
   - Send is disabled while `reason.trim()` is empty, while sending (label "Sending…"), and after
     an `already_awarded` or `not_found` reply.
   - The trimmed text is what is sent.

After sending:

- **201**: close the form, set `notice = { kind: "sent" }`, and update the point with a
  functional update:
  `setLoad((l) => l.status === "ok" ? { ...l, point: { ...l.point, review: { review_request_id: res.id, status: res.status, teacher_comment: res.teacher_comment, decided_at: res.decided_at } } } : l)`.
  `ReviewStatus` then shows "Waiting for your teacher".
- **409 `already_requested`**: re-fetch `GET /api/answers/{answer_id}/result`, find the point by
  `verdict_id`, and update `result` and `point` the same way (other loaded fields untouched).
  - Reload succeeds: close the form and set `notice = { kind: "already", message }` (the server
    message), so it shows under the status the reload brought.
  - Reload fails: keep the form open and show the server message in it (`role="alert"`).
- **409 `already_awarded`**, **404**: show the server message in the form (`role="alert"`) and
  disable Send. `already_awarded` can't normally happen (the button needs `!counted`, and
  `counted` is true whenever the AI awarded); the handling is defensive.
- **422** (the button prevents it): "Write a reason of up to 1000 characters."
- Anything else: "Couldn't send your request. Try again in a minute." Form stays open with its
  text.

The notice line, rendered in `WhyCard` right after `ReviewStatus`, is a
`p.small` with `role="status"` and `tabIndex={-1}`; focus moves to it when it appears:

- `sent`: "Sent. You'll find it in [My review requests](/student/reviews)."
- `already`: the server message, then the same link.

The "All points" list is not changed (it shows verdicts, not reviews).

### The link rule on both screens

- `Results.tsx` `PointRow`: `{!point.counted && !point.review && <Link ...?review=1>}`
  (today: `point.verdict !== "hit" && !point.review`).
- `PointDetail.tsx` why card: `point.review ? <ReviewStatus/> : !point.counted && !formOpen && <button>`
  (today the same condition, as a `Link` to the placeholder).

A hit that isn't counted (a correct P without its F, under F + P) now gets the link on Results
too. The backend accepts it (`awarded` is false).

### My review requests (`/student/reviews`, new `ReviewRequests.tsx`)

- Loads `GET /api/me/review-requests` once. Loading: `FullPageMessage` "Loading your review
  requests…". Error: the server message, or "Couldn't load your review requests.", in a card with
  **Back to papers**.
- `h1` **My review requests**; sub line "A teacher decides each one. Your mark changes only if
  they award the point."
- **Empty**: card "You haven't asked for a review yet. Open a point on your results and choose
  **Request teacher review**." with **Go to papers**.
- **Table** inside `<div className="table-scroll">` (new rule: `overflow-x: auto`), `table.list`,
  header cells `th scope="col"`, rows newest first as the server sends them:

  | Column | Content |
  | --- | --- |
  | Point | Link `${paper.source} ${paper.year} · ${question_number}${sub_question_label} ${code}` (e.g. "SPM Flow demo 2026 · 1b P2") to `/student/answers/${answer_id}/points/${verdict_id}` |
  | Your reason | The full `reason`, wrapping (it is shown nowhere else) |
  | Status | Pill: **Waiting** (`pill info`), **Awarded** (`pill ok`), **Kept** (`pill`), the same classes as `ReviewStatus` |
  | Teacher's comment | `teacher_comment` in quotes, or a muted "—" |
  | Sent | `utc(created_at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })` (e.g. "6 Dec, 10:52"); if decided, a second muted line "Decided " + `utc(decided_at).toLocaleDateString("en-GB", { day: "numeric", month: "short" })` |

- `StudentSection.tsx`: the `reviews` route renders this page (replacing the placeholder). It is
  not a wide page.

### `docs/spec.md`

Screen 7's row changes to: "Request review: a form on Point detail (opened from Results with
`?review=1`); My review requests: `/student/reviews`, a table linking to each point".

## Alternatives

- **A separate request page** (the mock-up): fits the screen list, but needs the answer id in the
  route anyway and repeats what Point detail shows. Rejected.
- **Show the AI's reason in the form** (the mock-up): helps the student argue, but undoes !37 on
  a miss. Rejected; the reveal is one click above the form.
- **A badge on the nav when a decision arrives**: needs a "seen" field and an endpoint in
  `reviews/`. Out of scope before the freeze.

## Risks (and what we accept)

- On a phone the form opens below the why card, under the fold if the hint and explanation are
  long: the scroll on `?review=1` covers the Results path; on Point detail focus moves to the
  textarea, which scrolls it into view.
- A student can ask about a point they never revealed and so argue badly. Accepted: the form
  points to the reveal.
- **Backend gap (Hazim)**: a reason of only spaces passes `min_length=1`, is trimmed to `""` and
  saved. The form never sends one, but the backend should reject it (e.g. a `strip` validator).
  Mentioned in the MR, not changed here.
- No frontend test runner exists; checks are `npm run build` and the browser.

## Detailed implementation

### Frontend: `frontend/src/pages/student/`

- `PointDetail.tsx`: `formOpen` / `notice` state; `RequestReview` component; the why-card button
  (with `ref`) and notice line; `?review=1` handling; the 201 update and the 409 reload; focus
  moves.
- `Results.tsx`: link condition and `?review=1` URL.
- `ReviewRequests.tsx` (new): the list page, with the `utc` helper.
- `StudentSection.tsx`: `reviews` route → `ReviewRequests`; remove the
  `points/:verdictId/review` placeholder route.
- `styles.css`: `.review-form` (spacing; counter right-aligned) and `.table-scroll`.
- `frontend/README.md`: add `ReviewRequests` to the page list.

### Setup for the checks (demo stack, `docker compose -p spmpractice up --build -d`)

- Seeded accounts (`backend/seed/accounts.json`): `student@demo.test`, `teacher@demo.test`
  (approved), `admin@demo.test`; password `DEMO_PASSWORD` from your env.
- The seed has no attempts. As `student@demo.test`, practise **SPM Flow demo 2026**, answer 1a
  with "I do not know" and 1b with "The athlete has an oxygen debt", and mark both (mock model):
  this gives misses, and a hit on 1b P3.
- For the empty state, register a second student at `/register` (or check #7 first).
- A teacher decision through the API (from the browser console on the site, or `curl` with a
  cookie jar): `POST /api/auth/login` `{ email: "teacher@demo.test", password }`, then
  `GET /api/teacher/review-requests?status=waiting`, then
  `POST /api/teacher/review-requests/{id}/decision` `{ decision: "award" | "keep", comment: "…" }`
  (comment required).

### Done when

1. Results: a missed point's **Request teacher review** opens its Point detail with the form open,
   in view and focused, and `?review=1` gone from the URL; a hit has no link; a point with a
   request shows its status and no link.
2. Point detail: Send is disabled until a non-space reason is typed; the counter shows n/1000;
   Cancel closes the form and focus returns to the button.
3. On an unrevealed miss the form shows the "compare with the scheme first" line and none of the
   scheme wording, explanation or reason; after the reveal the line is gone.
4. Sending shows "Waiting for your teacher" and the "Sent" line (focused) without a reload; going
   back and forward doesn't reopen the form.
5. With Point detail open in two tabs, sending from the second after the first shows "You already
   asked a teacher…" under the status.
6. `/student/reviews` lists the new request first with **Waiting** and the time in local time;
   the row opens that Point detail. After a teacher decision (setup above), the pill and the
   comment show there and on Point detail.
7. A student with no requests sees the empty state.
8. At 375px the table scrolls sideways inside its card.
9. `npm run build` passes; backend tests unchanged.
