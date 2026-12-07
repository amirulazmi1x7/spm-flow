# Teacher review: review queue and review a point (screens 9 and 10, `frontend/`)

Status: design agreed Dec 6 (Amirul), goldfish-tested Dec 6 ("ready after small fixes", all
applied), not yet built. Owner: Amirul.
Reviewer: Hazim (the `reviews/` backend is his). Frontend only: no backend change.

**Build on top of !38** (`frontend/review-requests`, itself on !37): this feature moves Point
detail's answer highlighter into a shared component, and !38 changes `PointDetail.tsx`.

## Problem

Students can now ask for a teacher review of a point (!38), but `/teacher` and
`/teacher/reviews/:reviewId` are placeholders, so nobody can decide one. This is the spec's main
"a person can override the AI" path: the teacher sees the student's answer, the student's reason,
the AI's verdict, quote and reason for every point, and the textbook passages, then keeps the
mark or awards the point with a comment.

The backend is on `main` (approved teachers only; others get 403, and an unapproved teacher is
already sent to `/pending` by `RequireRole`):

| Endpoint | What it returns |
| --- | --- |
| `GET /api/teacher/review-requests?status=` | `ReviewQueueItem[]`: `{ id, verdict_id, point: { answer_id, paper: PaperRef, question_number, sub_question_label, code }, topic: TopicOut \| null, ai_verdict: "hit"\|"close"\|"miss", ai_awarded, reason (the student's), status: "waiting"\|"kept"\|"awarded", created_at, decided_at }`. Without `status`: all requests, newest first |
| `GET /api/teacher/review-requests/{id}` | `ReviewDetail` = the queue fields plus `sub_question: { prompt, marks, rule_type: "any_n"\|"all", rule_n }`, `answer_body`, `answer_marks_awarded`, `points: ReviewPoint[]` (`{ code, text, verdict \| null, issue, quote, reason (the AI's), awarded, counted, is_reviewed_point }`, scheme order), `passages: ReviewPassage[]` (`{ chunk_id, form, page_start, page_end, content }`), `teacher_comment`. **404** "This review request was not found." |
| `POST /api/teacher/review-requests/{id}/decision` body `{ decision: "keep"\|"award", comment, suggested_wording? }` | `comment` 1–1000 characters; `suggested_wording` 1–500 or absent (stored as a **pending** accepted wording for an admin). **200** the updated `ReviewDetail`. **409** `already_decided` "This request has already been decided." **404** as above. An award recounts `answer_marks_awarded`; the AI verdict is never changed |

Notes from the code:

- `ReviewPassage.content` starts with the chunk's context-header line; show the body only (drop
  the first line), as Point detail does.
- Timestamps are UTC without an offset; parse with the `utc` helper (see Shared code).
- The mock-up's "It is also saved as a test case for checking the AI's marking" is **not built**
  (`docs/spec.md` lists it as open). Leave that sentence out.
- `ReviewDetail` does not return a suggested wording, or which teacher decided.

## Decisions (agreed Dec 6)

1. **One queue page with Waiting / Decided tabs and three counts**, from one fetch of every
   request (no `status`), split and sorted in the browser. The tab is in the URL (`?tab=decided`;
   no parameter means Waiting). "% awarded" shows only once there are 5 or more decided requests.
2. **Suggesting a wording is offered only when awarding**: a checkbox opens a text box filled with
   the student's quoted words for the reviewed point (empty if there is no quote), editable.
3. **Quotes are highlighted in the student's answer** with Point detail's highlighter, moved into
   a shared component used by both screens.
4. **After saving, the page shows the decision read-only**, with **Next waiting request** (the
   oldest remaining) and **Back to queue**. A 409 reloads and shows the other decision.

## Technical plan

### Shared code (new `frontend/src/components/`)

- `AnswerHighlight.tsx`: `TYPOGRAPHY`, `normalise`, `findQuote` and the `AnswerHighlight`
  component, moved unchanged in behaviour from `PointDetail.tsx`, with generic props:
  `AnswerHighlight({ body, quotes }: { body: string; quotes: { quote: string | null; current: boolean }[] })`.
  Point detail calls it with
  `quotes={result.points.map((p) => ({ quote: p.quote, current: p.verdict_id === point.verdict_id }))}`;
  the review screen with `quotes={detail.points.map((p) => ({ quote: p.quote, current: p.is_reviewed_point }))}`.
  Renders `<p className="answer-body">` with `mark` / `mark.mark-this` as today. The memo keys
  on `quotes`, so each caller wraps its `quotes` array in `useMemo` (a fresh array every render
  would recompute the ranges each time).
- `time.ts`: `utc(s)` (moved from `ReviewRequests.tsx`, which then imports it), plus
  `shortDateTime(d)` = `d.toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })`
  and `shortDate(d)` = `d.toLocaleDateString("en-GB", { day: "numeric", month: "short" })`.
  `ReviewRequests.tsx` uses them too.
- `passageBody(content)` (drop the first line) moves from `PointDetail.tsx` to
  `components/passage.ts`; both screens import it.
- `styles.css`: the `.point-detail .answer-body`, `.point-detail mark` and
  `.point-detail mark.mark-this` rules become `.answer-body`, `.answer-body mark` and
  `.answer-body mark.mark-this` (same look), so the component looks the same anywhere.

### Labels used on both teacher screens

- Point name: `${paper.source} ${paper.year} · ${question_number}${sub_question_label} ${code}`
  (e.g. "SPM Flow demo 2026 · 1b P2").
- AI verdict (queue item): `hit` + `ai_awarded` → "Correct"; `hit` + not awarded → "Correct, not
  counted"; `close` → "Close, not awarded"; `miss` → "Missing".
- Status pill: Waiting (`pill info`), Awarded (`pill ok`), Kept (`pill`), as in My review requests.
- Teacher award badge: "Awarded by teacher" (the same words as Point detail's point list).
- Both pages' root element is `<div className="teacher-review">` (styles below are scoped to it).
- Errors: `unwrap` always throws an `ApiError` carrying the server message, so the "Couldn't …"
  fallbacks below only show for network failures. Check `err.status` for 404 / 422 and `err.code`
  for `already_decided`.

### Screen 9: Review queue (`/teacher`, new `pages/teacher/ReviewQueue.tsx`)

- Loads `GET /api/teacher/review-requests` once. Loading: `FullPageMessage` "Loading review
  requests…". Error: the server message or "Couldn't load the review requests.", in a card (no
  link: the queue is the teacher's home page).
- `h1` **Review requests**; sub line "Students asked a teacher to check these points. You see only
  the answer attached to each request."
- **Counts** (`div.stats` of `.card` boxes; the number in `span.mark-big`, the words under it in
  `.small.muted`; new rule `.stats { display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 16px }`
  and `.stats > .card { flex: 1 1 180px; margin: 0 }`, so a missing box leaves no gap):
  - **N Waiting**: requests with `status === "waiting"`.
  - **N Decided this week**: decided requests with `utc(decided_at)` in the last 7 days.
  - **N% of decided requests awarded the point**: `round(100 × awarded / decided)`, only when
    decided ≥ 5; otherwise the box is left out.
- **Tabs**: `<nav className="subtabs" aria-label="Request status">` with two plain `<Link>`s (not
  `NavLink`, which ignores `?tab=` and would mark both active), **Waiting (N)** and
  **Decided (N)**, to `/teacher` and `/teacher?tab=decided`. The active one (from
  `useSearchParams`) gets `className="on"` and `aria-current="page"`. New rules: `.subtabs
  { display: flex; gap: 4px; margin: 0 0 12px }`, and `.subtabs a` / `.subtabs a.on` copying the
  look of `nav.tabs a` / `nav.tabs a.on` (the `nav.tabs` rules themselves are header-only:
  `flex: 1`, and `order: 3` on phones). Each table also gets a visually hidden `caption`
  ("Waiting requests" / "Decided requests").
- **Waiting tab**: waiting requests sorted by `created_at` ascending (longest wait first), in a
  `div.table-scroll` > `table.list`, `th scope="col"`:

  | Column | Content |
  | --- | --- |
  | Waiting since | `shortDateTime(utc(created_at))` |
  | Paper and point | The point name; under it, muted, `topic.chapter_title` if any |
  | AI verdict | The AI verdict label |
  | Student's reason | The reason, cut to 100 characters with "…" (the full text is on the review screen) |
  | (no header text; `<th scope="col"><span className="visually-hidden">Open</span></th>`) | Link **Review** (`btn sm`) to `/teacher/reviews/${id}` |

  Empty: card "Nothing to review. New requests appear here."
- **Decided tab**: decided requests sorted by `decided_at` descending. Same table, with
  **Decided** (`shortDate(utc(decided_at))`) instead of Waiting since, the status pill instead of
  the AI verdict, and the link text **Open**. Empty: card "No decisions yet."

### Screen 10: Review a point (`/teacher/reviews/:reviewId`, new `pages/teacher/ReviewPoint.tsx`)

Loads `GET /api/teacher/review-requests/{id}`. A non-numeric or ≤ 0 id skips the fetch (FastAPI
would answer 422) and shows "This review request was not found." as the error.
Loading: `FullPageMessage` "Loading this request…". Error: the server message (or "Couldn't load
this request.") in a card with **Back to queue**.

**Header**
- Crumbs: `<Link to="/teacher">Review requests</Link> › {point name}`.
- `h1` "Review: {point name}".
- Sub line: `sub_question.prompt`, then muted
  "{marks} marks, {rule} · Student currently has {answer_marks_awarded ?? 0} / {marks}", where
  rule is "any {rule_n} of {points.length} points" (`any_n`) or "all points" (`all`).

**Two columns** (`div.grid.g2`, one column under 720px), left then right:

Left:
1. **Student's answer** card: `AnswerHighlight` (the reviewed point's quote is `mark-this`).
2. **Student's reason** card: the reason in a `blockquote` (wrapping, full text).
3. **AI's marking** card: `ol.review-points`, one `li className={`point ${verdict ?? ""}`}` per
   point in scheme order (plain `point` when `verdict` is null, never `point null`):
   - First line: a verdict word, "Correct" / "Close" / "Not awarded" / "Not marked" (`verdict`
     null), then **{code}** {text}. If `counted && !awarded`: pill "Awarded by teacher". The
     reviewed point gets `aria-current="true"` and a pill "This request".
   - Look: Results' bordered style. Add `.review-points .point` to the selectors at
     `styles.css` lines 231–234 (`.sub-q .point, .point-detail .point …`), plus
     `.review-points { list-style: none; margin: 0; padding: 0 }`,
     `.review-points .point { padding: 8px 12px; font-size: 14px }` and
     `.review-points [aria-current="true"] { box-shadow: 0 0 0 2px var(--brand-soft) }`.
   - Then, if present: "Quote: “{quote}”" and "Reason: {reason}" (small).

Right:
4. **Textbook passages** card (`h2` "Textbook passages linked to this point"): each passage as
   `passageBody(content)` (`white-space: pre-line`) and a muted line "Biology Form {form} ·
   p. {page_start}" (or "pp. {page_start}–{page_end}" when they differ). None: "No textbook
   passages are linked to this point."
5. **Decision** card: the form while `status === "waiting"`, otherwise the decided view.

**The decision form**: `<section className="card" aria-labelledby="decision">` containing
`<h2 id="decision">Your decision on {code}</h2>` and then the `<form>`:
- `fieldset` with `legend` (visually hidden, "Decision") and two radios (`name="decision"`):
  **Keep the AI's mark (not awarded)** (`keep`) and **Award the point** (`award`). None selected
  at first.
- `label className="field"` **Comment to the student** for a `textarea` (`id="decision-comment"`,
  4 rows, `maxLength={1000}`, `aria-describedby="decision-comment-help"`), help text "The student
  sees this on their point and in My review requests."
- Only when **Award** is selected: a checkbox **Also suggest this wording for this point (sent to
  an admin)**. Checked: a `textarea` (`id="decision-wording"`, 2 rows, `maxLength={500}`) labelled
  "Wording", filled once (when first checked) with the reviewed point's `quote` cut to 500
  characters (`maxLength` doesn't cut text set from code), or "", with help
  "An admin approves it before the marker uses it." Switching back to Keep hides the checkbox and
  sends no wording.
- Buttons: **Save decision** (`btn`) and **Back** (`Link className="btn quiet" to="/teacher"`).
  Save is disabled until a decision is chosen, `comment.trim()` is non-empty and, if the wording
  box is showing, `wording.trim()` is non-empty; also while saving ("Saving…").
- Body: `{ decision, comment: comment.trim(), suggested_wording?: wording.trim() }` (the key only
  when the wording box is checked and showing).
- One muted line under the buttons: "Your decision is shown to the student on this point."

After saving:

- **200**: replace the loaded detail with the response; the card switches to the decided view;
  remember locally whether a wording was sent. Then fetch
  `GET /api/teacher/review-requests?status=waiting` (already oldest first) and take the first
  item whose `id` is not this one as "next" (`next` state: `loading` → `{ id } | none`; a failed
  fetch counts as `none`). Focus moves to the decided view's status line (`tabIndex={-1}`).
- **409 `already_decided`**: re-fetch the detail, show it (decided view), and show the server
  message above it (`role="alert"`); focus moves to the status line as after a 200. No next-request
  fetch (this teacher didn't decide it). If the re-fetch fails, keep the form and show the message.
- **404**: the server message in the form (`role="alert"`); a `gone` flag keeps Save disabled.
- **422**: "Check the comment (up to 1000 characters) and the wording (up to 500)."
- Anything else: "Couldn't save your decision. Try again in a minute." The form keeps its input.

**The decided view** (also what an already-decided request opens to):
- `p role="status"` with the status pill (**Awarded** / **Kept**) and, if `decided_at`,
  "on {shortDate(utc(decided_at))}".
- "Comment to the student:" and the `teacher_comment` in a `blockquote`.
- "Marks now: {answer_marks_awarded ?? 0} / {marks}".
- Only right after this teacher saved with a wording: "Wording sent to an admin for approval."
- Links: while `next` is loading, nothing; then **Next waiting request** (to
  `/teacher/reviews/${next.id}`) when one was found, otherwise the text "No more waiting
  requests."; and always **Back to queue**. For a request opened already
  decided, only **Back to queue** (no next-request fetch).

A small route wrapper keys the page by the id, so going to the next request starts a fresh page:
`export default function ReviewPointRoute() { const { reviewId } = useParams(); return <ReviewPoint key={reviewId} reviewId={Number(reviewId)} />; }`
(the `key` can't be set in `TeacherSection`, where `reviewId` isn't known).

### Routes (`pages/teacher/TeacherSection.tsx`)

- `index` → `ReviewQueue`; `reviews/:reviewId` → `ReviewPointRoute` (the default export of
  `ReviewPoint.tsx`). Tabs stay
  `[{ to: "/teacher", label: "Review queue", end: true }]`. Neither page is `wide`.

### `docs/spec.md`

Screens 9 and 10 keep their rows; add "plan `docs/plans/teacher-review.md`" to each.

## Alternatives

- **Fetch per tab with `?status=`**: scales better, but needs three calls for "decided" (kept and
  awarded separately, or a client merge) and no counts. Not worth it at demo scale.
- **Allow a suggested wording with Keep**: rejected; keeping the mark while approving the wording
  contradicts itself. An admin can still add a wording later.
- **No highlighting on the teacher screen**: simpler, no shared component, but loses the
  mock-up's main aid for judging the quote.
- **Return to the queue after saving**: the teacher loses sight of what they just decided.

## Risks (and what we accept)

- A third MR in a chain (!37 → !38 → this). If review asks for changes to !37 or !38, this branch
  is rebased.
- Every request is loaded on the queue page. Fine for the demo; switch to `?status=` paging for a
  real school.
- Two teachers deciding at once: the second gets 409 and sees the first decision (handled).
- **Backend gap (Hazim)**: as with the student reason, a comment or wording of only spaces passes
  the length check and is trimmed to `""`. The form never sends one; the backend should strip
  before checking. Mentioned in the MR.
- No frontend test runner; checks are `npm run build` and the browser.

## Detailed implementation

- `frontend/src/components/AnswerHighlight.tsx`, `time.ts`, `passage.ts` (new).
- `frontend/src/pages/student/PointDetail.tsx`: import the shared pieces; delete the moved code.
- `frontend/src/pages/student/ReviewRequests.tsx`: import `utc`, `shortDateTime`, `shortDate`.
- `frontend/src/pages/teacher/ReviewQueue.tsx`, `ReviewPoint.tsx` (new); `TeacherSection.tsx`.
- `frontend/src/styles.css`: generalised `.answer-body` rules; `.stats`; `.subtabs`;
  `.review-points` (as above); `.teacher-review blockquote { margin: 0; padding: 8px 12px;
  border-left: 3px solid var(--line); background: var(--bg); border-radius: 0 8px 8px 0;
  white-space: pre-wrap }`.
- `frontend/README.md`: list the teacher pages and `src/components/`.
- `docs/spec.md`: plan links on rows 9 and 10.

### Setup for the checks (demo stack)

- Accounts from `backend/seed/accounts.json`: `teacher@demo.test` (approved),
  `pending.teacher@demo.test` (not approved), `student@demo.test`; password `DEMO_PASSWORD`.
- As the student: practise **SPM Flow demo 2026** and mark 1a ("I do not know"), 1b ("The
  athlete has an oxygen debt") and 1c ("I do not know"). The seed has 1 + 4 + 4 written points;
  the mock model awards 1b P3, leaving **8 points that can be requested** (an awarded point gets
  409 `already_awarded`). Request reviews on at least 6 from Point detail, so 5 can be decided
  for the "% awarded" box and one stays waiting.

### Done when

1. `/teacher` as `teacher@demo.test` shows the counts, the Waiting tab oldest first, and each
   row's point name, chapter, AI verdict and cut-off reason; **Decided** switches tab and URL.
2. With fewer than 5 decided requests the "% awarded" box is absent; with 5 or more it shows.
3. A review page shows the prompt, marks and rule, the answer with the reviewed quote
   highlighted as `mark-this`, the full student reason, every point's AI verdict, quote and
   reason with the reviewed one marked, and passages without their header line.
4. Save is disabled until a decision and a non-space comment are given; the wording checkbox
   appears only for Award and fills with the quote.
5. Awarding shows the decided view with the new marks, "Wording sent to an admin" when one was
   sent, and **Next waiting request** opens the next oldest; the student then sees "Your teacher
   awarded this point" on Point detail and **Awarded** in My review requests.
6. Deciding a request already decided in another tab shows "This request has already been
   decided." and the earlier decision.
7. An empty Waiting tab shows "Nothing to review"; `/teacher/reviews/999999` shows the 404
   message with **Back to queue**; `pending.teacher@demo.test` lands on the waiting page.
8. Point detail's highlighting looks and behaves as before; My review requests' dates unchanged.
9. At 375px the review screen is one column and the queue table scrolls sideways.
10. `npm run build` passes; backend unchanged.
