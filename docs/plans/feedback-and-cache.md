# Feedback, marking cache and the content pack (Dec 4)

## Problem

Dec 4's checkpoint is real end to end on the VM. Four backend pieces were missing:

- `GET /verdicts/{id}/scheme-point` and `GET /verdicts/{id}/explanation` returned fixtures and
  checked no ownership; `GET /answers/{id}/result` sent `textbook_pages: []`.
- There was no marking cache (spec "Caching"; design notes §17).
- There was no script that exports the five reviewed papers into the content pack, and the
  textbook loader read `pages.json` image paths without checking where they point.
- The real papers have no hints (0 of 492 points), so a miss showed only "Show the scheme point".

Out of scope: admin upload, extraction review and publishing screens, prompt experiments
(Dec 5), the Point detail screen (Amirul), the evaluation runner and labels (Reece), and the
textbook pack itself (Hazim).

## Decisions (agreed 2026-12-05)

1. **Keep the scheme-based restatements.** About 202 prepared explanations only restate the point
   because no supporting passage was found. They are kept: an explanation does not need textbook
   support to be useful. The fallback text is only for points with no explanation at all.
   Linked textbook pages are never presented as verified support (wording below).
2. **Hint fallback = a page pointer.** No hint generation and no paid calls now.
3. **`MARKING_LOGIC_VERSION`** (bumped by hand) is in the cache key, together with the actual
   scoring settings, instead of a hash of `rules.py`.
4. **One marking context** is shared between the cache key and the model call, so the key always
   describes the inputs that produced the result.
5. **The reviewed export is the approved snapshot.** The export script compares it with the
   extraction database and stops on any difference.
6. **A fixed pack revision** is loaded on the VM. Reconciling a changed pack is a separate,
   open issue; no database reset is prescribed.
7. **The loader refuses a textbook image path outside the pack.**

## Feedback endpoints (`practice/`)

No response shape changes; `backend/openapi.json` is unchanged.

### Ownership

`repository.owned_verdict(db, verdict_id, student_id)` joins verdict → answer → attempt and
returns the verdict and its scheme point only when `attempts.student_id` is the caller. Anything
else (another student's verdict, an unknown ID) is 404 `not_found`, "Verdict not found." Both
routes stay student-only (`require_role("student")`), as before. Teacher access to results is
unchanged (`readable_answer`).

### `GET /verdicts/{id}/scheme-point`

The verdict's own point: `code`, `text`, `alternatives`. Allowed for any verdict (for hit and
close the wording is already on the result). No model call.

### `GET /verdicts/{id}/explanation`

- `explanation`: `scheme_points.explanation` when it is non-blank, as prepared, including the
  restatements. Otherwise the fallback:
  - with linked pages: "No explanation has been prepared for this point yet. The related
    textbook pages are below."
  - without: "No explanation has been prepared for this point yet."
- `passages`: the point's `scheme_point_pages` with rank ≤ `PASSAGE_RANKS` (2), the same chunks
  the marker sees. Order: rank, then chunk ID; each chunk once. `form` comes from the chunk,
  `printed_page` from the link (the chunk's first printed page), `chapter_title` from the chunk's
  topic ("Chapter N" when the chunk has no topic), `text` is the chunk content.
- No model call; nothing is generated during the request.

### `textbook_pages` on the result

One query for all the answer's points. For each point: its links with rank ≤ 2, as
`{form, printed_page}`, ordered by rank, then form and page, with duplicate pages removed. Points
without links get `[]`.

### Hints

For a miss: `scheme_points.hint` when it is set. Otherwise, when the point has a linked page:
"Read Form 4, page 112 of your textbook, then try again." (its first page). Otherwise `null`, and
the screen keeps only "Show the scheme point". The fallback never uses the scheme text. Hit and
close carry no hint (unchanged).

### Display wording (for Amirul)

The links come from search at ingestion (`scheme_point_pages`), not from a check that the page
supports the point. An "ungrounded" explanation does not mean its pages are irrelevant, and a
grounded one does not mean every listed page supports it. So:

- Label pages and passages **"Related textbook pages"** (Results: "Related textbook pages: Form 4
  p. 112"). Avoid "Source", "Evidence", "Supported by" or "The textbook says".
- Show the explanation under **"Explanation"** with no claim about where it comes from.
- On a miss, put the explanation after the hint and the "Show the scheme point" action: a prepared
  explanation (or restatement) states the point, so opening it reveals the answer.
- Known issue, not changed here: the model's `reason` (shown on misses) is written "for a teacher"
  (prompt v1) and may name the expected answer. To check in the dev cases.

## Marking cache (`marking/cache.py`, `marking/handler.py`)

`mark_sub_question` stays uncached; the evaluation runner, which calls it directly, always
measures the model. The cache lives in the worker path only.

### Key

SHA-256 of canonical JSON (sorted keys, UTF-8) of:

| Field | Why |
|---|---|
| `logic`: `MARKING_LOGIC_VERSION` | scoring, validation and normalisation code (below) |
| `scoring`: `{"fp_pairing_strict": FP_PAIRING_STRICT}` | the scoring settings in force |
| `provider`: `MODEL_PROVIDER` | mock and real results never collide |
| `model` | the model that marked (`mock` in mock mode) |
| `prompt_version`, `system`, `prompt` | `PROMPT_VERSION`, the system instruction and `build_prompt(context)`: everything the model saw, i.e. the question, diagram, points, alternatives, mandatory terms, pairs, examiner notes, scheme kind, rule, marks, approved accepted wordings and textbook passages |
| `sub_question_id` | as documented |
| `answer` | the exact answer text: case, symbols and spacing kept (`TB` ≠ `tb`) |

This is the spec's "scheme version", taken from the prompt the model actually received: it covers
everything the spec lists, plus the passages and the question.

**`MARKING_LOGIC_VERSION`** (`marking/cache.py`) must be bumped by any change that can change a
stored verdict for the same inputs: `marking/rules.py` (judging, mandatory terms, confusables,
pairing, `count_marks`), `marking/schemas.py` (validation, the quote check),
`llm/text.normalise_spacing`, and the `PointMark` → verdict mapping in `marking/service.py` or
`marking/handler.py`. Pointer comments in `rules.py` and `schemas.py` say so. A prompt change is
already covered by `PROMPT_VERSION` and the prompt text.

### Storage

Migration `answers.marking_key VARCHAR(64) NULL` with a non-unique index. `_store` writes it in
the same transaction as the verdicts and the `marked` status, so only a complete, successful
result has a key. A failed answer never has one. No new table: the cached result is the source
answer's `point_verdicts`.

### One context, no fingerprint race

`mark_sub_question` gains one optional keyword, `context: MarkingContext | None = None`. Without it
(the evaluation runner, every existing caller) it loads the context itself, as before. The worker
loads the context **once** in `run()`, computes the key from it, and passes the same object to the
marker, so the key always describes the inputs actually sent to the model. A context whose answer
differs from `answer_text` is refused (`ValueError`).

**If the scheme changes before the result is stored:** the result is stored under the key of the
inputs it was marked with (the old scheme). A request for the new scheme computes a different key,
so the obsolete result can never be reused for it. The marked answer itself keeps the result it
was marked with, as without a cache. If a point code was removed meanwhile, `_store` fails and the
job runs again against the new scheme (existing behaviour).

**Model:** the lookup uses the model the gateway would select (`mock` in mock mode, otherwise
`LLM_MARKING_MODEL`); a fresh result is stored under the key with the model the reply names
(`MarkingResult.model`). If they ever differ, the stored key simply never matches.

### Lookup and copy (worker `run()`, before any model call)

1. Load the context and compute the key.
2. Find the newest other answer with that key and status `marked`; load its verdicts with their
   point codes. They must be exactly the context's point codes in order, otherwise it is a miss.
3. **Hit:** build a `MarkingResult` from the source rows: verdict, issue, quote, `quote_found`,
   intended term, `awarded`, note, reason, and the source's model and prompt version (provenance).
   `marks_awarded` = `count_marks` over the copied awards with the context's rule and marks. The
   returned `apply` is the usual `_store`, which writes the destination's own verdict rows and key.
   No gateway call, no `llm_calls` row. The worker logs "cache hit (answer N)" with IDs only.
4. **Miss:** call the marker with the shared context, then store with the key.

Only `point_verdicts` (the AI's decisions) are copied. Review requests (teacher awards, comments,
the student's reason) and the student and attempt stay with the answers they belong to. A teacher
award on the source never changes the copy's marks.

**Leases:** a hit returns its `apply` through the same path as fresh marking, so `queue.finish`
fences it: a worker that lost its lease commits neither a copied nor a fresh result.

**Concurrent identical misses** both call the model and both store a keyed result; later lookups
take the newest. At temperature 0 the two normally agree. No locking is added.

## Content pack

```
content/pack/                     (gitignored, like all of content/)
  topics.json                     Hazim (07_pack.py)
  textbook/                       Hazim: pages.json + images, chunks.json,
                                  scheme_point_pages.json, scheme_point_explanations.json
  papers/<prefix>.json            this script: the approved snapshot, byte for byte
  papers/<prefix>/<kind>-NNN.png  this script: question and scheme page images
```

`backend/scripts/export_content_pack.py`:

1. Opens `content/section-a/live/extraction.db` **read-only** (SQLite `mode=ro`). Never writes to
   `live/`, never reassembles or re-extracts.
2. For each paper, builds the draft with `ingestion/draft.draft_document` and compares it with the
   approved `content/section-a/export/<prefix>.json` (both validated as `TrialPaper`). Any
   difference, or a paper missing on either side, is reported field by field and the script stops
   with exit code 1 **before writing anything**.
3. Copies each approved JSON and the paper's page images (from `paper_pages`, resolved inside the
   extraction files folder, names checked against the loader's pattern) into `content/pack/papers/`.
   It touches nothing else in the pack.

One `python -m app.ingestion.load_content <pack>` then loads in the required order: topics, papers
(scheme points), textbook pages, chunks and links, then explanations (`load_content.py`).

**Loader change:** a `pages.json` image must resolve to a file inside the pack's `textbook/`
folder; otherwise the load fails with a clear `ValueError` and nothing is committed.

**Fixed revision.** The VM loads one recorded pack revision (folder backed up on the team drive).
Loading the same pack again changes nothing. **Open issue, separate:** loading a *changed* textbook
pack is not reconciled: a chunk whose text changed is added as a new chunk and the old chunk's links
remain, and a changed explanation is ignored where one exists. That needs its own design; it is not
solved by resetting databases.

## Tests

- Endpoints: own verdict; another student's verdict and an unknown ID → 404 on both routes;
  a teacher can't use them; a prepared explanation, a restatement shown as is, the fallback with
  and without pages; passages ordered and unique, with form, printed page and chapter title.
- Result: textbook pages per point, ordered, no duplicates, `[]` without links; hint from the
  point, page-pointer fallback, `null` without pages; hit and close have no hint.
- Cache: miss then hit with no gateway call and no `llm_calls` row; separate verdict rows on the
  destination; marks recounted; `TB`/`tb` miss; mock and real keys differ; invalidation by an
  approved accepted wording, a scheme edit, the model, `MARKING_LOGIC_VERSION` and the scoring
  setting; a failed answer is never a source; a teacher award on the source isn't copied; a scheme
  change during marking stores the old key; a hit after a lost lease commits nothing;
  `mark_sub_question` called directly never reads the cache.
- MySQL (`-m mysql`): migration matches the models (existing test); a cache hit through the worker;
  `load_content` twice on a synthetic pack changes nothing and keeps explanations.
- Loader: an image path leaving the pack, and a missing image, load nothing.
- Export: identical snapshot → pack written; one changed point → exit 1, difference reported,
  nothing written (synthetic data only, never the copyrighted papers).

## Dev cases (blocked on Reece)

Reece's runner and the dev/held-out split are not on any branch yet. When they arrive: run his
runner on the **dev** cases only (20), uncached, with `gemini-3.5-flash-lite`, `marking-v1`,
temperature 0; record the settings and the `llm_calls` usage and cost; classify every disagreement
as model, content (scheme extraction), label, or implementation (rules, validation). No prompt
change to force agreement; prompt iteration is Dec 5.

## VM checkpoint (with Reece and Hazim)

1. Copy the pack (`gcloud compute scp`) into the files volume (`/data/content`); back it up.
2. Configuration: `ENVIRONMENT=production`, `STUB_AUTH=false`, `MODEL_PROVIDER=vertex`,
   `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `COOKIE_SECURE=true`, `DEMO_PASSWORD`.
3. Migrations (`alembic upgrade head`, includes `answers.marking_key`), then
   `python -m app.ingestion.load_content /data/content`, then `python -m app.retrieval.index`.
4. Run `load_content` again: the report says nothing loaded.
5. Deploy once more; `/api/health`; data still there.
6. Sign in as a demo student; open a real paper; type, reload, find the answer saved.
7. Mark; the real worker marks it; poll; read the result.
8. A miss: hint (or none), reveal, explanation (API until Point detail exists), a textbook page.
9. Start fresh, same text, Mark: a new `point_verdicts` set, no new `llm_calls` row.

Local tests do not prove this checkpoint.

## Deferred human acceptance review

Saved at Khayyum's request on 2026-12-05. This review is pending; saving it does not count as
sign-off or completion of the VM checkpoint. Revisit during the integrated student walkthrough.

- **Fair marks:** Reece and Hazim independently judge development cases against the question and
  the reviewed official scheme. Discuss disputed paraphrases, required scientific terms and
  spelling decisions. Ask someone familiar with SPM biology marking when the scheme is ambiguous.
  Khayyum uses the development set only; the held-out set stays with the independent evaluator.
- **Useful feedback:** Khayyum tries a correct answer, a paraphrase, a spelling mistake, an
  incomplete answer and a wrong answer. Check whether the feedback explains the problem and helps
  the student improve, and whether suggested textbook pages relate to the question.
- **Expected student flow:** save, leave, resume, mark, read feedback, reveal and rewrite. Check
  that the interface makes sense without someone explaining it. Verify Amirul's handoff to hide
  a miss's model reason until the student reveals the scheme point, so the hint comes first.
- **Accepted limitations in practice:** inspect examples of page-pointer hints, scheme-based
  restatements, missing explanations and imperfect textbook matches. Confirm they remain useful
  and are presented honestly; do not require another review of all five papers merely for this
  checklist.

Suggested session: 20–30 minutes on one real paper. Record the sub-question ref, answer, expected
mark, actual result and what felt unfair, confusing or unhelpful. Code tests verify the mechanics;
human review judges grading fairness and whether the learning experience meets expectations.
