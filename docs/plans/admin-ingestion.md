# Admin paper ingestion: upload, assign pages, extract, check, publish

Status: agreed Dec 6, 2026 (feature freeze day). **Backend implemented and locally verified;
deployment acceptance pending** (the VM checks at the end). Builds the admin side of
[Section A extraction](section-a-extraction.md), which stays the source for the extraction
pipeline itself (page map, the 16 requests, saved results, assembly, checks). This file covers
what the admin's HTTP API and the ingestion worker add around it. Owner: Khayyum (backend);
Amirul builds the screens against the contract below.

## Problem

The five built-in papers were extracted by a script. An admin must be able to add a sixth paper
on the deployed app: upload its question and scheme PDFs, assign the Section A pages, run the
same extraction, correct the draft, and publish it to students (or hide it again), without
spending more than the site's daily model budget and without a stale worker corrupting the draft.

## Technical plan

1. **Upload** (`POST /admin/papers`, one paper per request): both PDFs are checked (`pdfinfo`)
   and every page is rendered as a **low-resolution preview** (50 dpi PNG) inside the request,
   under **one overall time budget** of 45 s for both PDFs (the deployed nginx waits 60 s for
   the backend). Nothing is saved unless everything succeeds. The paper starts in
   `needs_pages`; no model call and no job.
2. **Assign pages** (`PUT …/page-map`): the existing `PageMap` validation; incomplete rows are
   allowed while working.
3. **Start** (`POST …/extract`): one `extract_paper` job per paper, created under the paper's row
   lock, with a cost estimate and an explicit confirmation when saved corrections would be
   replaced.
4. **The worker** runs the existing `run_extraction`. Just before each request it renders that
   request's pages at **150 dpi** (only pages the admin selected, so only Section A). Every
   database write is **fenced by the job's claim**: the lease is renewed in the same transaction,
   so a worker whose lease ran out writes nothing and stops.
5. **Check and correct** (`GET …/extraction`, `PATCH`, point add/delete, draft sub-question delete).
6. **Publish / unpublish**: publish only when the extraction is complete and current and the
   draft passes the trial-paper format.

Section A only, the existing pipeline unchanged; no automatic repair, no OCR, no new service.

## Alternatives considered

- **Render every page at 150 dpi in the upload request.** Measured on a laptop: 28–79 s for
  one PDF (Kedah, 45 pages: 79 s); slower on the VM. Exceeds the 60 s proxy timeout. Lost.
- **A separate `render_paper` job in the worker.** Works, but needs a new job type (migration),
  a "pages rendering" state the screens must handle, and cleanup of half-made papers when a
  render fails. Lost to previews in the request plus full pages in the extraction job.
- **Render only the first N pages, or require Section-A-only PDFs.** Section A ends anywhere
  from page 9 to 25 in the five papers; the admin would have to trim PDFs, and nothing could
  check it. The full-page render already covers only selected (Section A) pages. Lost.
- **Batch upload (several papers per request).** The upload form's rows each send their own
  request; each row gets its own result. No batch orchestration.
- **A new paper status for a budget pause.** `failed` plus the job error `GiveUp: daily_cap` is
  enough; the API shows it as `paused_for_budget`. No migration.

## Detailed implementation

### Files on the volume (`core/files.py`)

```
papers/{id}/question.pdf, scheme.pdf               uploaded PDFs (generated names)
papers/{id}/previews/{kind}-{NNN}.png              50 dpi previews (upload)
papers/{id}/pages/{kind}-{NNN}.png                 150 dpi pages (extraction, or on demand)
papers/.incoming/{uuid}/                           an upload being checked (deleted afterwards)
```

`paper_pages.image_path` always holds **the best image of the page so far**: the preview after
upload, the 150 dpi page once rendered. The student page endpoint (`papers/`) is unchanged; a
published uploaded paper shows sharp Section A pages and previews for the rest. The uploaded
file name is kept only as display text in `papers.question_pdf` / `scheme_pdf` (separators and
control characters removed, at most 200 characters); it is never part of a path.

### PDF checks and rendering (`ingestion/pdf.py`)

- `Deadline(seconds)`: one budget shared by every subprocess of an operation; each
  subprocess gets the time remaining, and an expired budget raises `PdfProblem("too_slow")`.
- `probe(pdf, deadline) -> pages`: `pdfinfo`. Exit status non-zero with "Incorrect password" →
  `pdf_password_protected`; other failures → `pdf_unreadable`; 0 or more than 60 pages →
  `too_many_pages`. Owner-password restrictions (printing, copying) don't stop rendering and are
  accepted.
- `render_previews(jobs, deadline)`: one `pdftoppm -r 50 -png` per PDF, both started together,
  killed when the budget runs out; the number of PNGs must equal the page count.
- `render_page(pdf, page_no, target, timeout)`: `pdftoppm -r 150 -f n -l n -singlefile -png`
  into `target` + `.tmp-<random>`, then `os.replace` (atomic on one filesystem), so an
  interrupted or concurrent render never exposes a partial PNG.

Messages carry only the code and a fixed sentence, never PDF text.

### Upload: `POST /admin/papers` (multipart)

Fields: `source` (1–100 chars), `year` (2000–2100), `paper_code` (default `4551/2`),
`total_marks` (default 60), `question_pdf`, `scheme_pdf` (files). Section is always `A`. A
source whose ref prefix wouldn't be valid (fewer than two letters, e.g. "123") → 422
`invalid_source`, since the prefix names every sub-question.

1. Stream each file into `papers/.incoming/{uuid}/{kind}.pdf`: more than **50 MB** → 413
   `pdf_too_large`; not starting with `%PDF-` → 422 `not_a_pdf`.
2. Within **45 s in total**: `probe` both, then `render_previews` both into
   `.incoming/{uuid}/previews/`. Over budget → 422 `upload_too_slow`.
3. Identity: a paper with the same source, year, paper code and section → 409 `duplicate_paper`
   (message names the existing paper id and status); a source whose derived ref prefix
   (`kl26`) another paper uses → 409 `ref_prefix_clash`. Backed by a **unique index** on
   `papers (source, year, paper_code, section)`, so a double-clicked upload gets the same 409.
4. Insert the paper (`needs_pages`, `uploaded_by`), rename `.incoming/{uuid}` to
   `papers/{id}`, insert one `paper_pages` row per page (image = preview), commit. If anything
   fails after the rename, `papers/{id}` is removed and the transaction rolled back.
5. `.incoming/{uuid}` is always deleted (`finally`). Leftover `.incoming` folders older than a
   day (from a killed process) are removed at the next upload.

201 → `AdminPaper`.

### Replace the PDFs: `PUT /admin/papers/{id}/files` (multipart)

For an upload with the wrong file(s). Both `question_pdf` and `scheme_pdf` are required.
Allowed only while the paper has **no saved extraction results, no draft questions, no open
job, no attempts, has never been published** (`published_at` null) and is not `extracting`,
`published` or `unpublished`; otherwise 409 `not_replaceable`.

The new files are checked and previewed exactly as in an upload, into `.incoming`, **before**
anything of the original is touched (a failure leaves the original upload as it was). Then,
under the paper's row lock: re-check the conditions, replace the `paper_pages` rows, reset
`page_map` to null and the status to `needs_pages`, update the display names; move
`papers/{id}` aside, move the new folder in, commit; if the commit fails the old folder is moved
back. The old folder is deleted after the commit. 200 → `AdminPaper`.

### Page images: `GET /admin/papers/{id}/pages/{kind}/{n}?size=preview|full`

Admin only, any status. `preview` (default) serves `image_path`. `full` renders the 150 dpi page
first if it isn't there (one page, 30 s timeout, at most two renders at once in the API process,
503 `busy` otherwise), under the paper's row lock so a file replacement can't interleave; then
sets `image_path`. The scheme PDF itself is never served. Sent with `Cache-Control: private,
no-store` (not the library's one-hour cache): the same URL shows a new image after a full-size
render or a file replacement, and the admin checks the draft against the current scans.

### Page map: `PUT /admin/papers/{id}/page-map`

Body: the 8 rows `{"1": {"question_pages": [...], "scheme_pages": [...]}, …}` (empty lists
allowed). Validated by `PageMap.parse` against the page counts (from `paper_pages`); out of
range or malformed → 422 `page_map_invalid`. Refused with 409 while `extracting`
(`extraction_running`) or once published/unpublished (`paper_frozen`). Saving doesn't change the
status. 200 → `{page_map, incomplete: [question numbers]}`.

### Estimate

Computed, never by a model call, from the requests the next run would make (missing, failed,
stale or forced; current `done`/`not_found` results are reused and cost nothing):

    estimated = pages to send × 1,600 input tokens × input price
              + requests × 3,700 output tokens × output price      (× 1.1 off the global endpoint)

Constants from the five-paper live batch (80 requests, 176 pages: 281k input and 294k output
tokens, $3.07; the formula gives $3.09). Prices: `ONLINE_PRICES` of
`LLM_EXTRACTION_PAPER_MODEL`. A normal request is **one call**. The gateway may retry once
(**up to two calls**), and the job makes up to three attempts, so a request that keeps failing
can make **up to six calls**: `worst_case_usd` = 6 × the estimate, shown separately as retry
exposure (failed calls often bill few or no tokens, but a timeout after generation can). The
estimate also returns the site's spend in the last 24 hours and the ceiling. A typical paper is
about $0.60.

### Start: `POST /admin/papers/{id}/extract`

Body: `{"questions": [2]?, "confirm_replace": false}`. In one transaction, under
`SELECT … FOR UPDATE` on the paper:

1. Status must be `needs_pages`, `needs_check` or `failed` (frozen → 409 `paper_frozen`;
   `extracting` or an open `extract_paper` job → 409 `extraction_running`).
2. The map must be complete → else 422 `page_map_incomplete` listing the rows.
3. `check_ref_prefix` → 409 `ref_prefix_clash`.
4. Site spend at `SITE_DAILY_COST_USD` → 429 `daily_limit_reached` ("Extraction is paused for
   today…"). The estimate is not compared with the remaining budget; it is shown.
5. `would_replace` = questions that have draft rows and will get a request (stale or forced).
   Non-empty and `confirm_replace` false → 409 `confirmation_required` naming them.
6. `request_reextract(questions)` if given (deletes those saved results **once**; the job's
   retries never clear them again), status → `extracting`, enqueue `extract_paper`
   `{"paper_id": id}`, commit.

202 → `{paper_id, job_id, status, estimate}`. A second concurrent Start waits on the row lock,
then sees `extracting` → 409.

### Worker: lease-fenced extraction

`jobs/` additions (small, generic):

- `queue.renew(db, claim, seconds, progress=None) -> bool`: `UPDATE jobs SET locked_until =
  now + seconds [, progress]` where the job is still running under this claim's token and its
  lease hasn't run out (database clock), in the caller's transaction. In MySQL the update also
  locks the job row until commit, so `reclaim_expired` (SKIP LOCKED) can't requeue it meanwhile.
- `queue.Lease(claim, seconds).renew(db, progress=None)`: raises `LeaseLost` when `renew` changed
  nothing.
- `handlers.Retry(code)`: requeue the job (or fail it on the last attempt) with a safe code in
  `jobs.error`, like `GiveUp(code)` fails it at once.
- `Handler.needs_lease` (default false): such handlers are called `run(db, payload, lease)`.
  `mark_answer` is unchanged.

`run_extraction(…, guard=None)` (batch script: no guard, unchanged). The handler's guard has
`fence(db, progress=None)` (= `lease.renew`), `before_request(db)` (the spending ceiling) and
`render(paper_id, kind, pages)` (150 dpi, files only). For each request that is not reused:

1. pause (2 s, not before the first);
2. **if any of its pages lacks a 150 dpi image:** `fence`, commit; render them (at most 120 s for
   the request's pages together); set their `image_path`;
3. `before_request`: spend at the ceiling → `GiveUp("daily_cap")`;
4. `fence`, commit (this also commits the new `image_path`s; a stale worker's are rolled back);
5. the model request (gateway: 120 s timeout, at most one retry);
6. one transaction: delete the question's draft (first request for it in this attempt), upsert
   the `extraction_runs` row, `fence(progress = "k of 8 questions extracted")`, commit.

The first status write (`extracting`) and the final settle (draft, `needs_check` /
`needs_pages`) are fenced the same way. The handler's `apply` is a no-op: everything was
committed under the fence, and `finish` marks the job done. If the worker dies between the
settle and `finish`, the next attempt reuses all 16 results and settles again (drafted questions
are not rewritten); publish and corrections are refused while the job is open.

**Lease: 360 s.** Longest time between two renewals: one request, 2 × 120 s + 1 s gateway pause
(+ 2 s pause before it), or one page render batch, 120 s. A stale worker can finish at most the
call already in flight (its result is then discarded); it makes no further request and updates
no page record.

**Failures:**

| Failure | Handling |
|---|---|
| Timeout, 429, 5xx, transport error, invalid output | Gateway retry (≤ 2 calls); still failing → row saved `failed`, the loop goes on |
| Any row `failed` after the loop | `Retry("N requests failed")`: requeued; the next attempt makes only failed/missing/stale requests. Details stay in `extraction_runs.error` ("Q6 scheme: timeout") |
| Attempts exhausted (3) | `on_failed`: paper `failed` (only if still `extracting`); results kept; Start resumes |
| Spend at the ceiling | `GiveUp("daily_cap")`: no retry; shown as `paused_for_budget` |
| Configuration: `vertex_auth_error`, `vertex_project_required`, `unpriced_model`, `vertex_http_401/403/404`, `mock_response_required` | The row is saved `failed`, the loop stops, `GiveUp(code)` |
| Input: incomplete map, frozen paper, ref prefix clash, missing page file or PDF | `GiveUp(code)` (`page_map_incomplete`, `paper_frozen`, `ref_prefix_clash`, `page_file_missing`) |
| Page render too slow or failing | `Retry("render_failed")` |
| Lease lost | `LeaseLost`: rolled back; the job is retried after the lease runs out |

No retry loop is added: at most 2 calls per request per attempt, 3 attempts per job. In mock
mode the worker answers with `extraction.mock_reply` ("[mock]" questions).

**Spending.** The ceiling is checked before each request (step 3), not reserved: marking, Ask and
extraction may each have calls in flight when it is reached, so the site can overshoot by
whatever is already running, not by one request. Every attempt is logged by the gateway.

### Review: `GET /admin/papers/{id}/extraction`

`{paper: AdminPaper, page_map, incomplete, estimate, problems, warnings, questions[8]}`.
`AdminPaper` carries status, page counts, display file names, and the latest job (status,
progress, attempts, error, `paused_for_budget`). For each question 1–8: the question row (id,
stem, diagram description, or null before a draft), its pages from the map, per kind a run
`{state: done|not_found|failed|stale|missing, error, model, result}` (`result` = the model
output as saved, with diagrams, warnings and every `printed_text`), and its sub-questions with
all fields, warnings and points. Each point's `printed_text` is attached by re-running assembly
in memory on the saved results, matched by sub-question label and point code (null when the
admin renamed the code or added the point). `problems` = what blocks publishing (below);
`warnings` = `paper_warnings`.

### Corrections (draft only)

All under the paper's row lock; allowed when the paper is `needs_pages`, `needs_check` or
`failed`, never published (`published_at` null) and has no open job; otherwise 409
`not_editable`. Request bodies are allowlists (unknown fields → 422). Checks that span fields
(any n ≤ points, F + P pairs) are left to publishing, so edits can come in any order.

| Endpoint | Fields / rules |
|---|---|
| `PATCH /admin/questions/{id}` | `stem`, `diagram_description` (null clears) |
| `PATCH /admin/sub-questions/{id}` | `prompt`, `marks` (1–20), `task`, `answer_type`, `scheme_kind`, `rule {type, n}` (n only for any_n), `notes` (each `point_id` a code of this sub-question) |
| `DELETE /admin/sub-questions/{id}` | 409 `in_use` if any answer points at it; deletes its points |
| `POST /admin/sub-questions/{id}/scheme-points` | `code` (P1, F1, …, unique here), `text`, `alternatives`, `mandatory_terms`, `pair`; appended |
| `PATCH /admin/scheme-points/{id}` | the same fields; renaming `code` updates the pairs and notes that name it |
| `DELETE /admin/scheme-points/{id}` | 409 `in_use` while a pair or note names it, or a verdict points at it |

`label` is not editable (it is the public ref); `extraction_warnings` are not editable. No
correction triggers reassembly; a later resume only builds drafts for questions that have none.

### Publish / unpublish

`POST …/publish`, under the row lock:

- `published` → 200, nothing changes.
- `unpublished` → `published` (rows were frozen at the first publish; the built-in papers have
  no saved results to check).
- `needs_check` with no open job → checks, then `published`, `published_at` = now:
  - the map is complete; all 16 results are current and `done` (no failed, stale, not-found or
    missing request);
  - `publish_problems` is empty (trial-paper format: marks filled in, ≥ 1 point, point codes,
    pairs, notes, any-n, all eight questions).

  Otherwise 422 `publish_blocked` ("3 problems block publishing; see the extraction check").
- Any other status → 409 `not_ready`.

`paper_warnings` (Section A marks ≠ 60, and every `extraction_warnings`) are review warnings,
not blockers. `POST …/unpublish`: `published` → `unpublished`; `unpublished` → 200 unchanged;
else 409 `not_published`. Answers, verdicts and reviews are untouched; students with an attempt
can still open the paper (`papers/service.readable_paper`). No delete endpoint for papers.

### Errors

The shared shape `{"error": {"code", "message"}}`. Codes above, plus `invalid_request` (422)
for malformed bodies.

### Schema

One migration: the index on `papers (source, year, paper_code, section)` becomes unique. No new
columns, statuses or job types.

### Other changes

- `python-multipart` (FastAPI file uploads) in `requirements.in`/`.txt`.
- `poppler-utils` (`pdfinfo`, `pdftoppm`) in `backend/Dockerfile`: the API checks and previews,
  the worker renders.
- `default_handlers()` registers `extract_paper`.

## Limitations (accepted)

- A sixth paper has no topics, hints, explanations or textbook links (those come from offline
  pipelines). Results still work with the existing fallbacks (no hint, no study pages, "Other"
  topic). Not built here.
- Published rows can't be corrected (students' answers point at them).
- The 45 s upload budget must be confirmed on the VM; if exceeded, lower the preview dpi.
- A requeued attempt starts at once (no backoff); 429s cost no tokens.
- A deploy during extraction delays the resume by up to one lease (6 minutes).
- The estimate is an average (± about 30%).
- Found in review, deferred (the priority is proving the workflow on the VM, not more features):
  - A draft paper with a mistyped source, year or paper code can't be deleted or renamed; it
    keeps that identity and its ref prefix. Possible fix: `DELETE /admin/papers/{id}` under the
    same conditions as file replacement.
  - Previews are PNG, about 0.5 MB a scanned page at 50 dpi (about 40 MB for the Kedah page
    picker). JPEG at quality 75 is about 130 KB and renders faster.
  - An on-demand full-size render holds the paper's row lock while it renders (about 1.5 s).
  - The gateway's 120 s limit applies per HTTP phase, not to the whole call; an extreme stall
    could outlast the 360 s lease and repeat one request.

## Tests

Fake extraction and temporary files; MySQL where row locks matter.

- Upload: success; missing fields; not a PDF; too large; unreadable / password-protected (pdfinfo
  output); over the time budget → error and nothing left behind; a hostile file name stays
  display text; duplicate and ref prefix clash → 409.
- Replace: allowed before extraction; refused after a saved result; a failing replacement keeps
  the original files and rows.
- Page map: incomplete saved; out of range → 422; refused while extracting.
- Start: incomplete → 422; confirmation required; budget → 429; two concurrent Starts on MySQL →
  one job.
- Worker: complete run through `run_once`; lease renewed during the run; a stale worker (lease
  expired mid-run) writes nothing more and makes no further request; failures → requeue → resume
  making only the failed request; attempts exhausted → `failed`; budget pause; configuration error
  stops after one request; marking worker unchanged.
- Corrections: allowlists, relationships (pair, notes, code rename), refused when frozen.
- Re-extract with confirmation rewrites only that question.
- Publish refused, corrected, published; student sees it; unpublish hides it, the attempt stays
  readable.
- Every new route: student and teacher → 403 (the route-auth test checks `require_role("admin")`).
- End-to-end mock smoke: upload synthetic PDFs → assign pages → worker → draft → correct →
  publish → student library → unpublish.

## Contract for the admin screens (Amirul)

Generated client: `backend/openapi.json` (operation ids in brackets). All routes are under
`/api/admin`, need an admin session, and answer errors as `{"error": {"code", "message"}}`;
show `message` as is.

**Papers list** (`GET /papers` [list_admin_papers]): `AdminPaper[]` with `status`, page counts,
and `job` (`status`, `progress` e.g. "5 of 8 questions extracted", `error`, `paused_for_budget`).
Poll one paper with `GET /papers/{id}` [get_admin_paper] (every 2 s while `status` is
`extracting`). Statuses: `needs_pages` (assign pages), `extracting`, `needs_check` (check and
publish), `failed` (see the extraction check; Start again resumes; `paused_for_budget` means
"daily spending limit reached; resume tomorrow"), `published`, `unpublished`.

**Upload form** ("one row per paper, + Add another paper"): one `POST /papers` [upload_paper]
per row, multipart: `source`, `year`, optional `paper_code`/`total_marks`, files `question_pdf`,
`scheme_pdf`. Send the rows one after another and show each row's own result. Takes up to about
45 s per row (keep a spinner). 201 → `AdminPaper`, then go to Assign pages. Errors per row:
409 `duplicate_paper` (message names the existing paper) or `ref_prefix_clash`; 413
`pdf_too_large`; 422 `not_a_pdf`, `pdf_unreadable`, `pdf_password_protected`, `too_many_pages`,
`upload_too_slow`, `invalid_source`. **Wrong file uploaded?** `PUT /papers/{id}/files`
[replace_paper_files] with both files, allowed until extraction starts (409 `not_replaceable`).

**Assign pages:** thumbnails from `GET /papers/{id}/pages/{kind}/{n}` [get_admin_paper_page]
(`kind` = `question` | `scheme`, `n` = 1…page count; low resolution); the large viewer may add
`?size=full` (150 dpi, about 2 s the first time; 503 `busy` → retry). Save with
`PUT /papers/{id}/page-map` [save_page_map], body `{"1": {"question_pages": [...],
"scheme_pages": [...]}, …, "8": {...}}` (always all eight rows; empty lists allowed) →
`{page_map, incomplete}`. Enable **Start extraction** when `incomplete` is empty. Show the
estimate from `GET /papers/{id}/extraction` → `estimate` (`estimated_usd` as "about $0.60",
`worst_case_usd` as "up to … if requests keep failing", `requests_reused`, and
`spend_last_24h_usd` of `ceiling_usd`). Highlight questions whose run state is `not_found`.

**Start / re-extract:** `POST /papers/{id}/extract` [start_extraction] with `{}` (start or
resume) or `{"questions": [2]}` (re-extract). If `estimate.would_replace` is non-empty, or the
answer is 409 `confirmation_required`, ask "Re-extracting Question 2 may replace your corrections
to it. Continue?" and send again with `"confirm_replace": true`. Other answers: 202
`{job_id, status, estimate}`; 409 `extraction_running` / `paper_frozen`; 422
`page_map_incomplete`; 429 `daily_limit_reached`.

**Extraction check** (`GET /papers/{id}/extraction` [get_extraction]): `questions[8]`, each with
`question_pages`/`scheme_pages` (show those page images on the left), `question_run` /
`scheme_run` (`state`, `error`, `result` = the saved model output), and `sub_questions` with
`points` (each with read-only `printed_text` beside the editable fields). `problems` = what
blocks Publish (show as a list); `warnings` and each sub-question's `extraction_warnings` = to
check. Edits (draft only; 409 `not_editable` once published or while extracting):

| Edit | Call [operation id] |
|---|---|
| Stem, diagram description | `PATCH /questions/{id}` [correct_question] |
| Prompt, marks, task, answer type, scheme kind, rule `{type, n}`, notes | `PATCH /sub-questions/{id}` [correct_sub_question] |
| Remove an invented sub-question | `DELETE /sub-questions/{id}` [delete_sub_question] |
| Add a missing point | `POST /sub-questions/{id}/scheme-points` [add_scheme_point] |
| Point code, text, alternatives, mandatory terms, pair | `PATCH /scheme-points/{id}` [correct_scheme_point] |
| Remove a point | `DELETE /scheme-points/{id}` [delete_scheme_point] (409 `in_use` while a pair or note names it) |

Send only the fields that changed. After each edit, re-fetch the extraction check (problems
change). **Publish** `POST /papers/{id}/publish` [publish_paper]: 422 `publish_blocked` (show
`problems`), 409 `not_ready`. **Unpublish** `POST /papers/{id}/unpublish` [unpublish_paper].
Both are safe to repeat.

## Handoffs and remaining checks

- **Amirul:** the screens above; nothing in `papers/` or `summary/` changed. A published uploaded
  paper shows sharp Section A pages and low-resolution previews of the other pages in Practice.
- **Reece:** `backend/Dockerfile` now installs `poppler-utils`; `python-multipart` was added to
  the requirements. Build the image and run the pipeline on this branch. CI today proves less
  than the local runs: the real-poppler tests (`tests/test_pdf.py`, the real-poppler case of
  `tests/test_smoke_admin_ingestion.py`) skip because the CI image has no poppler, and the
  MySQL tests (`tests/test_admin_ingestion_mysql.py`, the MySQL queue tests) run only with
  `TEST_MYSQL_URL` pointing at a test database. Adding `apt-get install poppler-utils` to the
  test job and a MySQL service with `TEST_MYSQL_URL` makes CI cover both. Security tests: the
  new `/api/admin/*` routes are covered by the route-auth test; add them to the 403 list.

### What is proven and what isn't

Routine tests use the fake extraction on purpose: failures, retries, the budget pause and stale
workers can be tested reliably with no spending. Proven locally (Dec 6): the full suite
(507 passed, 2 MySQL-only skipped); the MySQL tests against a local MySQL; real poppler on
synthetic PDFs; the real Kedah 2025 pair (36 + 10 MB, 45 + 31 pages) uploaded over HTTP in
9.1 s on a laptop, one full page in 1.5 s.

| Check | What remains unproven |
|---|---|
| Live extraction | Upload → rendered images → worker → Vertex with real model output on this new path (earlier runs used the batch script) |
| VM walkthrough | Upload timing, memory, volume permissions, proxy timeouts, worker restart and resume on the real deployment |
| CI coverage | Poppler and MySQL tests in Reece's pipeline (see above) |

- **VM check, before the feature counts as done** (Khayyum approves the paid run first):
  1. Upload the largest real PDF pair (Kedah 2025: 45 + 31 pages) and time it: must finish
     under 45 s. If not, lower `PREVIEW_DPI` and repeat.
  2. Assign pages for a sixth paper, check the estimate, start, watch progress to `needs_check`
     (≈ 16 requests, ≈ $0.60, within the day's $3.00 ceiling together with marking).
  3. Check and correct the draft against the scans; publish; practise it as a student; unpublish
     and publish again.
  4. Restart `worker-ingestion` during a run once: the job resumes after the lease (≤ 6 min)
     and makes only the missing requests.
