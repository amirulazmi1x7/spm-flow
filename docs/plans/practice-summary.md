# Practice summary (screen 8, `summary/`)

Owner: Amirul. Schedule: Dec 4 (late). Spec rows: "Practice summary", "Rewrite and mark again" in
[spec.md](../spec.md). Mock-up: `docs/mockups/html/student-06-summary.html`.

## Problem

After marking, a student needs to see where they are weak across the syllabus: which chapters
they lose points in, whether rewriting after feedback helped, what kind of mistakes they make,
and which textbook pages to read. Both endpoints exist as stubs returning fixture JSON
(`backend/app/summary/routes.py`); the response shape (`summary/schemas.py`) is already the
contract and does not change.

The obstacle: the summary is "by topic", but **the 5 real trial papers have no topic on any
sub-question** (`sub_questions.topic_id` is NULL; the trial JSONs carry none, noted in MR !22).
Only the demo seed has topics.

## Technical plan

### Grouping: chapter, worked out from the textbook links

Group by **chapter** (form + chapter number), not by DSKP section.

For each sub-question, its chapter is:

1. If `sub_questions.topic_id` is set: that topic's `(form, chapter)`.
2. Otherwise, a vote: for each of the sub-question's scheme points, take its `scheme_point_pages`
   row with `rank = 1`, then that row's chunk's `(form, chapter)` (`textbook_chunks.form`,
   `textbook_chunks.chapter`). The chapter with the most votes wins. Ties: the chapter of the
   point with the lowest `scheme_points.position` among the tied chapters.
3. No topic and no links: the sub-question has no chapter and is **left out of `topics`** (it
   still counts on the Results screen). It is not an error.

This is computed at request time, not stored.

### What is counted

Words used below: an **`Answer` row** is one *version* (`answers` table). An **answer group** is
all `Answer` rows with the same `(attempt_id, sub_question_id)`: one sub-question in one attempt.
The summary counts answer groups. Only groups with at least one row whose `marking_status =
"marked"` count. Non-text sub-questions are never marked, so they never count. Sub-questions with
`marks IS NULL` (only possible in an unpublished draft) are skipped.

- **First try** = the group's marked row with the lowest `version`.
- **Latest** = the group's marked row with the highest `version`. For a group with one marked
  row, latest = first try.
- **Earned of a row** = its stored `answers.marks_awarded`. This is exactly what the Results
  screen shows: marking stores it with `marking.rules.count_marks` (the "any n" and marks caps),
  and a teacher's "award" decision re-stores it through `reviews.service.recount_marks`
  (`reviews/service.py`, `decide()`). Do **not** recount in the summary.
- **Total of a row** = `sub_questions.marks`. (So "any 3 of 4" counts out of 3, not 4, as on
  Results.)
- A topic's `first_try` = Σ earned / Σ total over the first tries of all its groups.
- A topic's `after_feedback` = Σ earned / Σ total over the **latest** rows of **all** its groups
  (groups that were never rewritten count their single row), **only if at least one group in the
  topic has two or more marked rows**; otherwise `null`.
- Edge cases, for the record: a marked row can't be marked again (409), so "first marked" never
  changes; a failed row between two marked rows is ignored; a teacher award on a later row
  changes only `after_feedback`.
- "Start fresh" starts a new attempt, so a paper practised twice contributes two first tries.
- `paper_count` = distinct `attempts.paper_id` among the topic's answers.
- `enough_practice` = the topic's `first_try.total >= 5`.
- "n points so far" on the screen = `first_try.total`.

### Common issues, pages to read, wording to practise

All three use the `point_verdicts` of each group's **first-try** row that are **not counted**
(`awarded` is false and no review request on the verdict has `status = "awarded"`):

- `common_issues`: count verdicts with `verdict` in (`close`, `miss`) by `issue`, excluding
  `none`. Most common first, ties by issue name. At most 3 per topic.
- `pages_to_read`: for those same verdicts, their scheme point's `rank = 1` link →
  `TextbookPageRef(form = chunk.form, printed_page = link.printed_page)`. If a point has several
  `rank = 1` rows, use the one with the lowest `chunk_id`; a point with none is skipped. Order by
  how many of the topic's verdicts point to the page (most first), then form, then printed page.
  Unique. At most 3 per topic. A page may belong to another chapter than the topic (the link is
  per point); that is accepted. Telling a student where a missed point is explained, without
  its wording, is intended.
- `wording_to_practise` (one list for the whole summary, not per topic): verdicts with
  `verdict = "close"`, a non-empty `quote`, and `issue` in (`loose_wording`,
  `missing_qualifier`, `wrong_term`, `misspelled_key_term`).
  `you_wrote` = the quote; `scheme_expects` = `intended_term` for `misspelled_key_term`, else the
  scheme point's `text` (Results already shows this text for close verdicts). Includes groups
  whose sub-question has no chapter. Order: first-try row's `marked_at` descending, then
  verdict id descending. Unique by `you_wrote` (case-insensitive, first kept), at most 5.
  **Never from `miss` verdicts**: a missed point's wording is hidden until the student asks
  (`/verdicts/{id}/scheme-point`), and the summary must not reveal it.

### The topic object

`TopicOut` is filled at chapter level:

- `form`, `chapter`: the chapter.
- `chapter_title`: from any `topics` row with that form and chapter; if there is none,
  `"Chapter {n}"`.
- `section_code`: `str(chapter)` (e.g. `"7"`); `title`: the same as `chapter_title`.
- `TopicOut` is shared (`core/schemas.py`) and its docstring says "one section of the DSKP
  syllabus". In the summary it is a chapter: add that to the `TopicResult.topic` field's
  description in `summary/schemas.py` (description only; no shape change).

Topics are ordered by form, then chapter.

### Endpoints (shapes unchanged)

- `GET /attempts/{id}/summary`: `scope = "attempt"`, only that attempt's answers. The attempt
  must be the student's own; otherwise 404 (`practice.repository.owned_attempt`). Closed
  attempts are allowed.
- `GET /me/summary`: `scope = "all"`, `attempt_id = null`, every attempt of the student.
- `disclaimer`: the fixed text now in `stubs/fixtures/summary.json`.
- A student with nothing marked gets `topics = []` and `wording_to_practise = []` (200, not 404).

### Screen (single column, top to bottom)

Routes: **My progress** tab (`/student/progress`) → `/me/summary`.
`/student/attempts/:id/summary` → the attempt summary, linked from a "Practice summary →" button
on the Results screen.

Top to bottom, one column:

1. **Header:** "Practice summary", and the scope: the paper's name, e.g. "SPM Flow demo 2026"
   (attempt) or "All your practice" (all). `PracticeSummary` has no paper field, so the attempt
   view also calls `GET /attempts/{id}` and uses its `paper.source` and `paper.year`. The attempt
   view links to "See all your practice"; the all view has no link back.
2. **Points by chapter** card: one row per topic, with:
   - the chapter title and form;
   - a bar showing `first_try` (green ≥ 70 %, yellow 50–69 %, red < 50 %) and its text
     "5 of 9 points · 2 papers";
   - if `after_feedback` is set, a second line: "After feedback: 9 of 9";
   - the most common issue and its count, e.g. "Everyday wording (2)", from a new short label
     map `ISSUE_LABEL` in `issues.ts` (absent → "Missing point", loose_wording → "Everyday
     wording", missing_qualifier → "Missing detail", wrong_term → "Wrong term",
     misspelled_key_term → "Spelling", incorrect → "Incorrect", contradiction → "Contradiction",
     rejected_wording → "Rejected wording");
   - if `enough_practice` is false, the pill "Not enough practice yet" and "n points so far"
     instead of the bar.

   Below the table: "Chapters are estimated from the textbook pages linked to each scheme
   point."
3. **Suggested focus** card (worked out on the screen): the 2 topics with `enough_practice` and
   the lowest `first_try` ratio below 70 %, each with its most common issue and its
   `pages_to_read` as links to `/api/textbook/{form}/pages/{page}`. Hidden if no topic
   qualifies.
4. **Wording to practise** card: a two-column table (You wrote → Scheme expects). Hidden if the
   list is empty.
5. **Disclaimer** (`warnbox`) with the response's text, then a "Practise another paper" button
   to `/student`.

Empty state (no topics): "Mark some answers to see your summary." with a link to the library.

Issue wording lives in `src/pages/student/issues.ts`: move `ISSUE_TITLE` (Results' long
wording) there from `Results.tsx`, and add `ISSUE_LABEL` (the short labels above) beside it.

## Alternatives

- **Group by DSKP section (`7.3`)** instead of chapter: finer, but a wrong link vote moves a
  point to the wrong section more often, and each section collects too few points to pass the
  "enough practice" threshold. Rejected.
- **Fill `sub_questions.topic_id` once at ingestion** (Khayyum or Hazim's code, checkable by a
  person): cleaner and the long-term fix, but it depends on teammates the day before the feature
  freeze. Rejected for now. If they add it later, rule 1 above uses it automatically.
- **Count raw scheme points** (4 for "any 3 of 4"): makes a full-marks answer look like 3/4 and
  disagrees with the Results screen. Rejected.
- **Count every marked version**: a student who rewrites five times would weigh five times as
  much. Rejected; first try and latest only.
- **Side-by-side layout from the mock-up**: needs scrolling sideways on small screens and buries
  "Wording to practise". Replaced by one column.

## Risks (and what we accept)

- **A wrong chapter.** The links are search results (8 of 10 sample points matched, figure
  chunks crowd the top 3). A wrong vote sends a student to the wrong chapter. Chapter level and
  the on-screen note soften this; it is not removed.
- **The threshold of 5 points is a guess.** With one paper, most chapters will say "not enough
  practice yet". That is the honest answer.
- **Speed.** `/me/summary` reads all of a student's answers, verdicts and links on each request.
  At class scale (a few attempts per student) this is a few hundred rows. No cache.

## Detailed implementation

### Backend: `backend/app/summary/`

- `repository.py` (new): queries only.
  - `marked_answers(db, student_id, attempt_id | None)` → every `Answer` row with
    `marking_status = "marked"` for the student's attempts (or one attempt), with `attempt.paper_id`.
  - `sub_questions_with_topics(db, ids)` → `SubQuestion` + its `Topic` (outer join).
  - `rank1_links(db, scheme_point_ids)` → `{point_id: (chunk.form, chunk.chapter, link.printed_page)}`.
  - `points_by_sub(db, sub_ids)` → scheme points ordered by `position`.
  - `verdicts_for(db, answer_ids)` → `PointVerdict` + `SchemePoint` + `ReviewRequest`
    (outer join), as in `practice.repository.verdicts_with_points` but for many `Answer` rows
    (the first-try rows only).
  - `chapter_titles(db)` → `{(form, chapter): chapter_title}` from `topics`.
- `service.py` (new): `attempt_summary(db, student_id, attempt_id)` and
  `my_summary(db, student_id)`. Both call one `build_summary(db, answers, scope, attempt_id)`.
  `chapter_of(sub, topic, points, links)` is a pure function (the vote), tested on its own.
- `routes.py`: replace the two `fixture(...)` calls with the service. Keep `require_role("student")`.
- Delete `backend/app/stubs/fixtures/summary.json` (move the disclaimer text into
  `service.py` as a constant). In `tests/test_stub_routes.py` remove only the two summary
  entries from `STUDENT_GETS`; keep the check that an admin gets 403 on `/api/me/summary`.
- `openapi.json`: unchanged except descriptions; run `scripts/export_openapi.py`.

### Tests: `backend/tests/test_summary.py` (demo seed, fake model)

The demo seed has one paper with three text sub-questions (1a = 1 mark, 1b = 3 marks "any 3 of
4", 1c = 2 marks), all with topics in Form 4 chapter 7. The fake model only returns hits and
`absent` misses. So:

- Tests that need `close` verdicts or other issues (8, and any `common_issues` check beyond
  `absent`) insert `PointVerdict` rows directly on a marked `Answer` row.
- Test 10 sets the sub-question's `topic_id` to NULL and deletes its points' `scheme_point_pages`
  rows inside the test.
- The vote, ties, ordering across chapters, the "Chapter n" fallback and an empty `topics` table
  are covered by pure-function tests of `chapter_of` and the topic builder.
- Test 6 uses 1a + 1b (4 points, not enough) and 1b + 1c (5 points, enough).

1. Nothing marked → 200, empty topics and wording.
2. Mark 1a–1c → one topic from the seed's own topics; first try equals the Results marks; after
   feedback is null.
3. Rewrite one answer and mark again → `after_feedback` set; `first_try` unchanged.
4. A teacher award on a first-try verdict raises `first_try.earned` by one (capped).
5. "Any n" cap: a sub-question with 4 points, any 3, all hit → 3 of 3.
6. `enough_practice` false under 5 points, true at 5.
7. Another student's attempt → 404; `/me/summary` never includes another student's answers.
8. `wording_to_practise` includes a close verdict's quote and never a miss's scheme text.
9. `chapter_of`: own topic wins; vote picks the majority; tie → lowest position; no links → None.
10. A sub-question with no topic and no links is left out without an error.

### Frontend: `frontend/src/pages/student/`

- `Summary.tsx` (new): takes `scope` from the route; fetches the matching endpoint; renders the
  five blocks above.
- `issues.ts` (new): `ISSUE_TITLE`, moved from `Results.tsx`.
- `StudentSection.tsx`: `progress` → `<Summary />`; add `attempts/:attemptId/summary`.
- `Results.tsx`: "Practice summary →" button under the question list.
- `styles.css`: `.bar` / `.bar.warn` / `.bar.bad` if the mock-up's are missing.
- Regenerate `src/api/schema.d.ts` first (`npm run gen:api`); it is stale on `main`.

### Done when

- Both endpoints return real data on the demo seed and on a real paper (chapters from links).
- The screen shows all five blocks in one column, and the empty state.
- Backend tests pass; `ruff`, `tsc` and `npm run build` pass.
