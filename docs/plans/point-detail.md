# Point detail (screen 6, `practice/` + `frontend/`)

Status: design agreed Dec 5 (Amirul), goldfish-tested Dec 5 ("ready after small fixes", all applied), not yet built. Owner: Amirul. Backend reviewer: Khayyum
(the two verdict endpoints live in his `backend/app/practice/` module).

## Problem

Results (`/student/attempts/:attemptId/results`) shows one line per scheme point. A student who
missed or nearly hit a point needs one place to understand **why**: the marker's reason, what the
scheme expected, a prepared explanation, their own words, and the textbook page to read. They
should also be able to ask a follow-up question answered only from the textbook.

Two endpoints this screen needs still return fixture data:
`GET /api/verdicts/{verdict_id}/scheme-point` and `GET /api/verdicts/{verdict_id}/explanation`.
This feature makes them real.

## Technical plan

### Route

`/student/answers/:answerId/points/:verdictId`

- `answerId` is the `Answer` row (version) the verdict belongs to; the page needs it for
  `GET /api/answers/{answer_id}/result`.
- Results' **"Explain + textbook"** link changes from `/student/points/${point.verdict_id}` to
  `/student/answers/${answerId}/points/${point.verdict_id}`. `PointRow` gets a new prop `answerId`,
  passed by its parent as `result.result.answer_id` in the `points.map`.
- Today that link (and "Request teacher review") only renders when
  `point.verdict !== "hit" && !point.review`. Change: **"Explain + textbook" renders for every
  point** (hit and points under review too, since this page shows the review status and the
  textbook). "Request teacher review" keeps its current condition.
- If `verdictId` is not among the result's `points`, show the error state
  "This point isn't part of that answer." (no extra request).
- The review link (`/student/points/:verdictId/review`) is **unchanged** here. The review form is
  the next spec (`docs/plans/review-requests.md`).

### Layout: two panes, textbook always on the right

Same wide layout as Practice: `AppLayout`'s `wide` predicate also matches this route. In
`StudentSection.tsx`: `const isPointDetail = (p: string) => /^\/student\/answers\/[^/]+\/points\/[^/]+$/.test(p);`
and pass `wide={(p) => isPractice(p) || isPointDetail(p)}`. `main.wide` sets `padding: 0`, so
`.point-detail` sets its own padding (20px, like `.practice`).

- **Left column** scrolls, top to bottom (blocks 1–5 below).
- **Right pane** is the textbook viewer, `position: sticky` so it stays in view while the left
  side scrolls.
- At `max-width: 720px` (the breakpoint already used in `styles.css`) the panes stack:
  textbook goes **below** the left column, not sticky.

### Data loaded on open (in parallel unless noted)

| Request | Used for |
|---|---|
| `GET /api/answers/{answerId}/result` | verdict, reason, quote, expected/hint, note, review badge, answer body, all points, marks |
| then `GET /api/attempts/{result.attempt_id}` | paper name for the crumbs (`{source} {year}`), `paper.id` |
| then `GET /api/papers/{paper.id}` | the parent question's `number` and the sub-question's `label` and `prompt` (find the sub by `result.sub_question_id` across `questions[].sub_questions[]`, keeping its parent question) |
| `GET /api/verdicts/{verdictId}/explanation` | explanation + passages. **For a miss, fetched only after the reveal** (it gives the point away) |
| `GET /api/sub-questions/{result.sub_question_id}/study-pages` | "For this question" pages. A 404 (paper unpublished) means no pages, not an error |

The page shows its error state only if `result` or `attempt` fails (message: the `ApiError`
message, e.g. "Answer not found.", and a "Back to papers" link). Everything else degrades:
- `paper` fails (e.g. 404 because the paper was unpublished after the student started): no
  question label or prompt; the title is just `Point {code}`.
- `explanation` fails (any error, including 404): the "Why" block says "Couldn't load the
  explanation." and the "For this point" chip group is left out.
- `study-pages` fails (any error, including 404): no "For this question" group.

### Left column

**1. Header**
- Crumbs: `Papers › {paper name} › Results › Point {code}`. "Results" links to
  `/student/attempts/{attempt_id}/results?sub={sub_question_id}`.
- Title: `Question {question.number}{label} · Point {code}` (e.g. "Question 1b · Point P2"; `label` alone is just "b").
- Under it, the sub-question prompt (muted), then
  `This answer: {marks_awarded} of {marks} marks · version {version}`.

**2. Why this point** (card with the same border colours as Results: `hit` green, `close`
yellow, `miss` red; plus a visually-hidden label "Correct:" / "Close:" / "Not awarded:")
- **hit**: "Awarded." The scheme point (`expected`) and "You wrote: {quote}".
- **close**: `reason`; "You wrote: {quote}"; "Scheme expects: {expected}". For
  `issue == "misspelled_key_term"` also show "Correct spelling: {intended_term}".
- **miss**: `reason`; the `hint` in a hint box; a button **Show the scheme point**. Clicking
  it calls `GET /verdicts/{id}/scheme-point` and `GET /verdicts/{id}/explanation`, then shows the
  point's `text`, and "Also accepted: a; b" when `alternatives` is non-empty, followed by the
  explanation. The reveal is not remembered: reloading hides it again (same as Results).
- `note` (e.g. the F + P note), when present, as a small muted line.
- **Explanation** (hit and close at once; miss after the reveal): the `explanation` text under
  the heading "Why". If `explanation` is `null`: "No explanation has been prepared for this point
  yet. The textbook page on the right covers it."
- **Review**: if `point.review` is set, show its status: waiting "Waiting for your teacher",
  kept "Your teacher kept the mark", awarded "Your teacher awarded this point", plus
  `teacher_comment` if any. If `counted` is false and there is no review, a button
  **Request teacher review** linking to `/student/points/{verdictId}/review`.

**3. Your answer**
- The answer `body` in a `pre-wrap` block, with every point's `quote` highlighted in `<mark>`:
  this point's quote gets class `mark-this` (stronger), other quotes plain `<mark>`.
- Matching: quotes are **not** always exact substrings. Marking accepts a quote that matches the
  answer after `normalise_spacing` (`backend/app/llm/text.py`: typographic quotes and dashes →
  plain, runs of whitespace → one space; case kept). The frontend does the same: build a
  normalised copy of `body` with an index map back to the original characters, normalise the
  quote the same way, find its **first** occurrence, and highlight the original range. The
  typography map, copied exactly from `_TYPOGRAPHY`: `‘` `’` → `'`; `“` `”` → `"`; `–` `—` → `-`;
  no-break space (U+00A0) → space. Then whitespace runs → one space (JS `\s`), and leading/trailing
  whitespace is dropped. Skip a quote that still isn't found. If two ranges overlap, keep this point's
  range; otherwise keep the earlier-starting one and drop the other.
- If this point has no quote (usually a miss): a muted line "Nothing in your answer matched this
  point." under the block.

**4. All points for this answer**
- One compact row per point in scheme order: code, colour border, label (Correct / Close /
  Not awarded, "Awarded by teacher" when `counted && !awarded`). Text: `expected` for hit/close;
  "Hidden until you open it" for a miss (never the scheme text).
- Every row but the current one links to its own point detail. The current row is marked
  `aria-current="true"` and not a link.

**5. Ask about this question**
- Heading "Ask about this question"; one line: "Answers come only from your textbook, and each
  sentence shows its page."
- `<textarea maxlength=300>` with an `n/300` counter. **Ask** is disabled while the text is
  blank or a request is in flight. Button text while waiting: "Asking…".
- `POST /api/sub-questions/{sub_question_id}/ask` with `{ "question": text }`.
- Only the latest answer is shown (no history). It replaces the previous one.
- `covered: true`: each sentence as a paragraph with a link-styled button
  "Form {form} p. {printed_page}" (from `source`) that opens that page in the right pane.
- `covered: false`: show `message`. If `pages` is non-empty: "Closest pages:" then one button
  per page, opening it in the right pane.
- Errors: show the server's `ApiError.message` under the box for 429 (`rate_limited`,
  `daily_limit_reached`) and 404. For 503, or a network failure:
  "The tutor isn't available right now. Try again in a minute." The typed question is kept.

### Right pane: textbook viewer

- **Page chips**, in up to three labelled groups. Each chip is a button "F{form} p.{page}":
  - "For this point": the explanation's `passages` pages, in the order returned, de-duplicated.
    For a miss, this group appears only after the reveal.
  - "For this question": study pages, minus any already in the first group.
  - "From your question": the latest Ask answer's pages (cited `source` pages when covered,
    else `pages`), minus pages already shown. Replaced by each new Ask.
- **Current page** starts at: the first "For this point" page, else the first "For this
  question" page. Without any, the pane shows "No textbook page is linked to this question yet."
  For a miss before the reveal, it starts on the first study page. After the reveal it does
  **not** jump. The new chips just appear.
- Clicking a chip, or a page link in the Ask answer, sets the current page. The chip for the
  current page is marked `aria-pressed="true"`.
- **Image**: `<img src="/api/textbook/{form}/pages/{page}" alt="Biology Form {form}, page {page}">`.
  On image error: "This page isn't available." in place of the image.
- **Prev / Next** buttons change the page by ±1 in the same form. Prev is disabled on page 1.
  There is no known last page. A missing page shows the image-error message.
- **Passage text**: under the image, for each passage whose `printed_page` is the current page,
  show "From the textbook, {section_code} {chapter_title}" and its `text`. No highlight box on the
  image: we have no coordinates.

### Backend: the two verdict endpoints become real

Both stay `require_role("student")`, same paths, same response models except one field.

**Ownership**: the verdict's `answer` → `attempt.student_id` must be the signed-in student.
Otherwise, or if the id doesn't exist: 404 `not_found` "Point not found." (no leaking of
whether the id exists).

**`GET /api/verdicts/{verdict_id}/scheme-point`** → `SchemePointReveal`
`{verdict_id, code: point.code, text: point.text, alternatives: point.alternatives}`. Allowed for
any verdict (hit, close or miss). Hit and close already show the text, so nothing new leaks.

**`GET /api/verdicts/{verdict_id}/explanation`** → `PointExplanation`
- `explanation`: `point.explanation`. **Schema change:** `explanation: str | None`, since some
  real points have none.
- `passages`: from `scheme_point_pages` for the point, joined to `textbook_chunks`, ordered by
  `rank`, then `chunk_id`; at most 3 (`MAX_PASSAGES = 3`). Each `TextbookPassage`:
  - `chunk_id`, `form` = chunk.form, `printed_page` = `scheme_point_pages.printed_page`
  - `section_code` = chunk.section_code
  - `chapter_title` = the `Topic.chapter_title` for (chunk.form, chunk.chapter), the first by
    `section_code`; fallback `f"Chapter {chapter}"`
  - `text` = `chunk_body(chunk.content).strip()` (reuse `app.ask.checks.chunk_body`, which drops
    the context header line)
- No model call.

**Out of scope**: `PointResult.textbook_pages` in `answer_result` stays `[]`. The viewer uses the
explanation's passages instead. Teacher access to these endpoints is the review spec's concern.

## Alternatives

- **Khayyum makes the endpoints real.** Lost: he owns marking/practice and is busy before the
  freeze, and the screen can't be demoed on fixtures. He reviews instead.
- **One column with the textbook as a block (first draft).** Lost: the user wants the page always
  in view as the reference while reading the reason and asking.
- **Show the explanation for a miss straight away.** Lost: it gives away the point the hint is
  trying to make the student recall. Same reason Results hides the text.
- **Put the review form on this page.** Deferred to the review-requests spec, to keep this one
  small.
- **Ask history (chat).** Lost: each Ask costs a model call and has per-student limits (5 per
  10 minutes, 30 per day). One answer at a time keeps it a lookup, not a chat.
- **Highlight the passage on the page image.** Not possible: chunks have no coordinates.

## Risks (and what we accept)

- **Touches Khayyum's module.** Small, isolated change (two handlers, one repository function,
  fixtures deleted), and he reviews the MR.
- **Schema change** (`explanation` nullable) changes `openapi.json` and the generated TS types.
  Nothing on main reads `explanation` today except fixtures.
- **Up to 6 requests on open.** Acceptable for one screen. Three of them are chained
  (result → attempt → paper). Shows "Loading…" until those three finish.
- **Ask costs money per question.** Bounded by the existing server limits. The button is
  disabled while waiting, so double clicks don't double-spend.
- **Highlight matching is client-side** and uses first occurrence. A quote that appears twice
  highlights the first one. Accepted.
- **Prev/Next may land on pages that don't exist** (no page count is known). Shows a message,
  not a broken image.

## Detailed implementation

### Backend

- `backend/app/practice/repository.py`
  - `owned_verdict(db, verdict_id, student_id) -> tuple[PointVerdict, SchemePoint]`: join
    `Answer` and `Attempt`, filter `Attempt.student_id`; raise `NotFound("Point not found.")`.
  - `point_passages(db, point_id, limit) -> list[tuple[SchemePointPage, TextbookChunk]]`.
  - `chapter_title(db, form, chapter) -> str | None`.
- `backend/app/practice/service.py`: `reveal_scheme_point(db, user_id, verdict_id)` and
  `point_explanation(db, user_id, verdict_id)`, plus `MAX_PASSAGES = 3`.
- `backend/app/practice/routes.py`: the two handlers call the service with `db` and `user.id`.
  Remove the `fixture` import and the "STUB" line in the module docstring.
- `backend/app/practice/schemas.py`: `PointExplanation.explanation: str | None` (comment:
  "None when not prepared").
- Delete `backend/app/stubs/fixtures/scheme_point.json` and `explanation.json`. If nothing else
  imports `app.stubs`, delete the `backend/app/stubs/` package.
- `backend/tests/test_stub_routes.py`: remove the two `STUDENT_GETS` entries. If the list is
  then empty, remove it and `test_student_get_stubs_answer`. Keep the other tests, and update the
  module docstring: what's left are request-validation and role tests, not stubs (keep the file
  name, to keep the diff small).
- Regenerate `backend/openapi.json` (`python scripts/export_openapi.py`), then
  `npm run gen:api` in `frontend/`.

### Tests: `backend/tests/test_point_detail.py` (demo seed, fake model)

The demo paper demo26: 1b has points P1–P4 with hints and explanations in
`backend/seed/papers/demo-2026.json`. Rank-1 links: P1/P2 → page 902 (`fermentation` chunk),
P3/P4 → 903 (`oxygen-debt`), in `backend/seed/textbook/scheme_point_pages.json`. Copy the
`ids` fixture and the `start` / `answer` / `run_worker` helpers from `test_summary.py` (with
`NOTHING = "I am not sure."`; the fake model misses every point whose key words are absent).
"Another student" is `sign_in("other.student@demo.test")`, which creates a second student
(the seed has one).

1. Answer 1a with `NOTHING`: its P1 verdict is a miss. Reveal returns `code == "P1"`,
   `text == "Lactic acid fermentation"`, `alternatives == ["anaerobic respiration"]`. Answer 1b
   with `NOTHING`: P4's reveal has `alternatives == ["to repay the oxygen debt by removing lactic
   acid"]`, and P2's has `[]`.
2. Another student gets 404 `not_found` on both endpoints. A teacher gets 403. An unknown id
   gets 404.
3. Explanation for 1b P1 returns the seeded explanation and one passage: page 902, form 4,
   `chapter_title` from the topic list, and `text` without the header line (does not start with
   "Demo textbook").
4. With `point.explanation = None` set in the DB: `explanation` is `null`, and passages are
   still returned.
5. With the point's `scheme_point_pages` rows deleted: `passages == []`.
6. Passage order and limit: `scheme_point_pages` is unique on `(scheme_point_id, chunk_id)`
   and the seed has 4 chunks. For 1b P1, delete its existing rows, then insert one row per seed
   chunk (sorted by chunk id) with ranks 3, 1, 2, 1 and each chunk's `page_start` as
   `printed_page`. Expect 3 passages: the two rank-1 chunks in `chunk_id` order, then the rank-2
   chunk.

`test_openapi_snapshot.py` passes after regenerating.

### Frontend: `frontend/src/pages/student/`

- `PointDetail.tsx` (new): the page above. The miss reveal is written inside `WhyCard` (it also
  fetches the explanation, so `MissHint` in Results is not reused); Results keeps `MissHint`
  unchanged. Small components inside: `WhyCard`, `AnswerHighlight`,
  `PointList`, `AskBox`, `TextbookPane`. Reuse `ISSUE_TITLE` / `issueLabel` from `./issues`
  where an issue is named.
- `StudentSection.tsx`: add the route `answers/:answerId/points/:verdictId`. Remove the
  `points/:verdictId` placeholder but keep `points/:verdictId/review`. Extend the `wide`
  predicate to match `/student/answers/<id>/points/<id>`.
- `Results.tsx`: `PointRow` gets `answerId`; "Explain + textbook" goes to the new route and shows
  for every point (see Route).
- `styles.css`: `.point-detail` two-column grid (left flexible, right ~45%), sticky right pane,
  `mark.mark-this`, page chips, stacking at 720px. Reuse the existing `.point.hit/.close/.miss`
  border colours.

### Done when

- `pytest` and `ruff` pass. The openapi snapshot is updated, and `npm run build` passes
  (typecheck).
- In the browser on the demo stack, from Results:
  - A miss shows the hint and no scheme text until **Show the scheme point** is clicked.
  - A close shows "You wrote / Scheme expects".
  - The textbook pane stays visible while scrolling the left side.
  - Chips switch pages.
  - An Ask answer's page links open in the pane.
  - Other point rows navigate between points.
- MR opened with Khayyum as reviewer, with a full description.
