# Admin: Papers and upload (screens 11 and 12, `frontend/`)

Status: design agreed Dec 7 (Amirul), goldfish-tested Dec 7 ("not ready": 2 blockers, all
findings applied), built Dec 7. Owner: Amirul.
Reviewer: Khayyum (the backend is his: `backend/app/ingestion/`). Frontend only: no backend change.
Mock-up: `docs/mockups/html/admin-01-papers.html` (table and upload form on one page). Backend
contract and the frontend handoff: `docs/plans/admin-ingestion.md` ("Frontend handoff").

This is the first of three admin paper pages. The others, each with its own spec later:
**Assign pages** (screen 17, `/admin/papers/:paperId/pages`) and **Extraction check** (screen 13,
`/admin/papers/:paperId`). Jobs and failures (screen 16) is cut.

## Problem

`/admin` (the admin's home tab, "Papers") is a placeholder. Without it an admin can't see which
papers exist or where each one is in the flow, can't upload a new paper, and can't unpublish or
publish a paper again. The backend for all of it is on `main`.

The flow a paper goes through (statuses are `AdminPaper.status`):

```
upload ──▶ needs_pages ──(Assign pages, Start extraction)──▶ extracting ──▶ needs_check ──(Extraction check, Publish)──▶ published ⇄ unpublished
                                                                  ├──▶ failed (Start again on the paper resumes)
                                                                  └──▶ needs_pages again (a question wasn't found on its pages)
```

Backends on `main` (admin only; others get 403):

| Endpoint | What it does |
| --- | --- |
| `GET /api/admin/papers` | `AdminPaper[]`, every status, newest first: `{ id, source, year, paper_code, section, total_marks \| null, status, question_pdf, scheme_pdf, question_page_count, scheme_page_count, created_at, published_at \| null, job: AdminJob \| null }`. `AdminJob` = `{ id, status: queued\|running\|done\|failed, progress \| null (e.g. "5 of 8 questions extracted"), attempts, max_attempts, error \| null (a code such as "GiveUp: daily_cap"), paused_for_budget }` |
| `POST /api/admin/papers` (multipart) | Fields `source` (1–100 chars), `year` (2000–2100), `paper_code` (default `4551/2`, 1–20), `total_marks` (default 60, 1–200), files `question_pdf`, `scheme_pdf`. The server checks and renders previews of both within **45 s**. **201** `AdminPaper` (status `needs_pages`). **409** `duplicate_paper` (message names the existing paper) or `ref_prefix_clash`; **413** `pdf_too_large` (over 50 MB); **422** `not_a_pdf`, `pdf_unreadable`, `pdf_password_protected`, `too_many_pages`, `upload_too_slow`, `invalid_source`; **503** `poppler_missing` (server setup). Every message is written for people. A form-validation failure is a 422 `invalid_request` whose message names the field ("body.year: …") |
| `POST /api/admin/papers/{id}/unpublish` | `published` → `unpublished`, **200** `AdminPaper`; already `unpublished` → 200 unchanged; otherwise **409** `not_published` |
| `POST /api/admin/papers/{id}/publish` | `unpublished` → `published`, **200** `AdminPaper`; already `published` → 200 unchanged (a `needs_check` paper is published from the Extraction check, not here); other statuses → **409** `not_ready`; **422** `publish_blocked` only for `needs_check` |

There is **no delete or rename** for a paper (`admin-ingestion.md`, "deferred"): a mistyped
source, year or code stays.

## Decisions (agreed Dec 7)

1. **One paper per upload**, not the multi-row form in `docs/spec.md` row 12. The next step
   (Assign pages) is per paper anyway; a single form has no per-row state or sequencing. The spec
   row is updated to say so.
2. **Live updates by re-fetching the list every 3 s while any paper is `extracting`**, stopping
   when none is. Not per-paper polling.
3. **No Publish for `needs_check` papers in the list.** Publishing needs the blocking problems
   resolved, and those are shown on the Extraction check. The list only offers **Unpublish**
   (published) and **Publish again** (unpublished).
4. **Details show only what `AdminPaper` has** (marks, page counts, job progress, error). The
   mock-up's "8 questions · 31 sub-questions" and "2 warnings" would need one extra request per
   paper.
5. **Upload form under the table**, always visible. (The mock-up has it beside the table; stacked
   here so the table keeps the full width.)

## Technical plan

### Shared rules

- **Root**: `<div className="admin-page">` around everything, including the `h1`.
- **Paper label**: `paperLabel(p) = `${p.source} ${p.year} · ${p.paper_code}`` (e.g. "Kelantan
  2026 · 4551/2"), a local helper in `Papers.tsx`.
- **Errors**: as in `docs/plans/admin-wordings-teachers.md`: `unwrap` throws `ApiError` with a
  readable message; show `err instanceof ApiError ? err.message : <fallback>`.
- **Live regions**: the page always renders one `<p className="flag" role="alert">` and one
  `<p className="small" role="status" tabIndex={-1}>` above the table (empty when there is
  nothing to say). An Unpublish or Publish again clears both before it starts. The upload form
  has its **own** `<p className="flag" role="alert">` under its button.
- **Dates**: `shortDate(utc(...))` from `components/time.ts`.
- **API types**: run `npm run gen:api` first (`backend/openapi.json` on `main` already has the
  admin paper paths; `src/api/schema.d.ts` doesn't yet). Commit the regenerated file.

### Screen 11: Papers (`/admin`, new `pages/admin/Papers.tsx`)

- **Load**: `GET /api/admin/papers` once on mount → "Loading papers…" (`FullPageMessage`, as in
  `TeacherApprovals.tsx`); on error, the error card with `role="alert"` (fallback "Couldn't load
  the papers."). The upload form is **not** shown while loading or on a load error.
- **Quiet re-fetch**: a `reload` counter in the effect's dependencies; a re-fetch keeps the table
  on screen until the new list arrives; a failed re-fetch keeps the old list and shows nothing
  (the next one may succeed).
- **Polling**: `const extracting = load.status === "ok" && load.papers.some(p => p.status ===
  "extracting")`, computed **above** the early returns (all hooks are). An effect on
  `[extracting]`: while `extracting` is true, `setInterval(() => setReload(n => n + 1), 3000)`,
  cleared in the cleanup (also on unmount). Each tick is a quiet re-fetch. A re-fetch already in
  flight when Unpublish succeeds can briefly show the old status for one tick; accepted.
- **Header**: `h1` "Papers"; `p.sub` "Upload a trial paper and its answer scheme, assign its pages,
  then check what the AI extracted before students can see it."
- **Table** (`card table-scroll` > `table.list.admin-table`, visually hidden caption "Papers"),
  columns **Paper**, **Status**, **Details**, and a last column with a visually hidden header
  "Action". One row per paper, in the order the API returns:

  | `status` | Status pill (`span.pill` + class) | Details (`td.small`) | Action |
  | --- | --- | --- | --- |
  | `needs_pages` | "Needs pages" `info` | `${question_page_count} + ${scheme_page_count} pages · ` then, if `job` is null, "pages not assigned yet", else "some questions weren't found on their pages" | Link `btn sm` **Assign pages** → `/admin/papers/${id}/pages` |
  | `extracting` | "Extracting…" `info` | `job?.progress ?? "Waiting to start…"` | none |
  | `needs_check` | "Needs check" `warn` | "Extracted · check it before publishing" | Link `btn sm` **Check** → `/admin/papers/${id}` |
  | `failed` | "Extraction stopped" `bad` | see **Failed details** below | Link `btn sm quiet` **Open** → `/admin/papers/${id}` |
  | `published` | "Published" `ok` | `Published ${shortDate(utc(published_at))}` (if `published_at`), then ` · ${total_marks} marks` (if `total_marks !== null`) | Link `btn sm quiet` **Open** → `/admin/papers/${id}`, then `ConfirmButton` **Unpublish** (tone `quiet`) |
  | `unpublished` | "Unpublished" (plain `pill`) | "Hidden from students" (+ ` · ${total_marks} marks` as above) | Link **Open** as above, then `ConfirmButton` **Publish again** (tone `primary`) |

  The Paper cell: `paperLabel(p)` in `<b>`, and under it `div.tiny.muted` "Uploaded
  ${shortDate(utc(created_at))}". The action cell is a `div.row` (links and buttons side by side).
- **Failed details**: if `job?.paused_for_budget` → "Daily spending limit reached. Start it again
  tomorrow from the paper."; else if `job?.error` → `Stopped (${job.error}). Open the paper for details.`;
  else "Extraction stopped. Open the paper for details." (`job.error` can also read like "lease
  expired (attempt 3 of 3)"; shown as is.)
- **Empty list**: a `card empty` "No papers yet. Upload one below." in place of the table.
- **Unpublish**: `ConfirmButton` with question `Unpublish ${paperLabel(p)}? Students can't start it
  any more; answers already given stay.`, confirm label "Unpublish". **Publish again**: question
  `Publish ${paperLabel(p)} again? Students can start it from the library.`, confirm label
  "Publish". **Each `ConfirmButton` gets `key={p.status}`**: on success the row is replaced in
  place (it doesn't leave the list, unlike !42), and `ConfirmButton` only leaves its "Saving…"
  state on failure, so without a new key the new button would stay stuck on "Saving…". Both
  call `change(p, "unpublish" | "publish")`, which posts to
  `` `/api/admin/papers/{paper_id}/${action}` `` (this template path type-checks):
  - clear alert and notice; `POST /api/admin/papers/{id}/{action}`;
  - **200**: replace that paper in the list with the returned `AdminPaper`; notice
    `Unpublished ${paperLabel}.` / `Published ${paperLabel} again.`; move focus to the status line
    (`setTimeout(…, 0)`, as in !42); return `true`;
  - **error**: alert with the message (fallback "Couldn't change this paper."); on a **409** or
    **422** also bump `reload` (the paper changed elsewhere); return `false`.

### Screen 12: Upload a paper (in `Papers.tsx`, component `UploadForm`)

- A `section` (`aria-labelledby`) under the table: the `h2` "Upload a paper" **outside** the card
  (its `.admin-page h2` margin spaces it from the table), then a `card` holding the form.
- A `form` (`noValidate`, own validation below). Each field uses the SignIn pattern
  `<label className="field"><span>Year</span><input …/></label>`:
  - **State / source** `input type=text`, `maxLength={100}`, placeholder "e.g. Kelantan";
  - **Year** `input type=number`, `min=2000 max=2100`, default `new Date().getFullYear()`;
  - **Question paper (PDF)** `input type=file accept="application/pdf,.pdf"`;
  - **Answer scheme (PDF)** same;
  - a closed `<details>` with `summary` "Other settings" holding **Paper code** (text, default
    `4551/2`, `maxLength={20}`) and **Total marks** (number, default 60, `min=1 max=200`).
- **"Will be added as"** line (`p.small.muted`, under the fields): `Will be added as:
  ${source.trim()} ${year} · ${paperCode.trim()}` once source is non-blank (year shown as typed;
  if it is empty, "(year)" in its place), followed by "A paper
  can't be renamed or deleted later, so check it." Always shown once source is non-blank.
- **Check before sending** (first failure goes in the form's alert, nothing is sent). Every
  submit first sets the alert to `""`, then to the new text in the next tick (`setTimeout(…, 0)`),
  so the same message twice is announced again:
  - source blank after trim → "Enter the state or source.";
  - year not a whole number in 2000–2100 → "Enter a year between 2000 and 2100.";
  - paper code blank → "Enter the paper code."; total marks not a whole number in 1–200 →
    "Total marks must be between 1 and 200.";
  - a file missing → "Choose the question paper PDF." / "Choose the answer scheme PDF.";
  - a file larger than 50 MB (`file.size > 50 * 1024 * 1024`) → `${file.name} is larger than 50 MB.`
  The server checks everything again; these only save a wasted upload.
- **Send**: build a `FormData` (`source` and `paper_code` trimmed, `year`, `total_marks` as
  strings, the two files) and call
  `unwrap(api.POST("/api/admin/papers", { body: formData as never }))`. openapi-fetch 0.13 sends a
  `FormData` body as is (the browser sets the multipart boundary).
- **While sending**: a `fieldset disabled` wraps the fields **and** the button, so all are
  disabled; before disabling, focus moves to the status line under the button (`p.small.muted`,
  `tabIndex={-1}`, `role="status"`) so it isn't lost to `<body>`; the button reads `Uploading… ${seconds} s` (a 1 s interval counting up from 0, cleared
  when the request ends or on unmount); a `p.small.muted` under it: "The server checks both PDFs
  and prepares page previews. This can take up to a minute; keep this page open."
- **Success (201)**: `navigate(`/admin/papers/${paper.id}/pages`)`, **only if the form is still
  mounted** (a `mounted` ref as in `ConfirmButton.tsx`); otherwise do nothing, so an admin who
  went to another tab isn't pulled back. The same guard applies to every `setState` after the
  request.
- **Error**: the form's alert shows the message (fallback "Couldn't upload the paper."). For a
  status 0 or 5xx error (e.g. nginx's 60 s timeout gives 504) the server may still have added the
  paper, so append " It may still have been added; check the list above." and bump the page's
  `reload` (the form gets an `onMaybeAdded` callback). Then the
  fields keep their values (file inputs keep their files) so the admin can fix one thing and send
  again. Focus stays where it was (the alert announces itself).
- **Leaving during an upload**: not blocked. The server finishes and the paper appears in the
  list with `needs_pages`; the admin can continue from **Assign pages**.

### Placeholder for Assign pages

- `AdminSection.tsx`: add `papers/:paperId/pages` → `<Placeholder title="Assign pages"
  mockup="admin-01-papers.html" note="Assign the question and scheme pages for this paper. This
  screen is coming next." />`, next to the existing `papers/:paperId` route (order doesn't
  matter: React Router ranks routes, and `papers/:paperId` doesn't match `/papers/5/pages`). The extraction
  check placeholder stays.

### Styles (`styles.css`, admin block)

- `input[type=number]` gets the same rule as `input[type=text]` (add it to that selector list).
- `.admin-page input[type=file] { display: block; font-size: 14px; }`.
- `.upload-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0 16px }` around the four
  main fields, and in the **admin** `@media (max-width: 720px)` block (the one holding
  `.compare`, after `.compare`'s rule) `.upload-grid { grid-template-columns: 1fr }`. The base rule goes **before** that
  media block (next to `.compare`), or it overrides the one-column rule.
- `.admin-page fieldset { border: 0; padding: 0; margin: 0; min-width: 0 }`.
- `.admin-page details summary { cursor: pointer }` if not already covered.

### Routes and docs

- `AdminSection.tsx`: index route → `Papers`; the Assign pages placeholder above.
- `frontend/README.md`: add Papers to the admin page list.
- `docs/spec.md`, screens table:
  - row 11: Mock-up column add "; plan `docs/plans/admin-papers.md`"; On `main` → "Implemented:
    `/admin` (papers table; Unpublish / Publish again)";
  - row 12: Mock-up column → "Part of `admin-01-papers.html`; plan `docs/plans/admin-papers.md`";
    "What the user does there" → "One paper per upload (source, year, question PDF, scheme PDF;
    paper code and marks under Other settings); duplicate refused by the server. Then goes to
    Assign pages"; On `main` → "Implemented: the upload form on `/admin` (counted as implemented
    though it shares the Papers route)";
  - row 17: On `main` → "Placeholder route: `/admin/papers/:paperId/pages`";
  - the summary line under the table becomes exactly:
    "On `main`: 13 implemented screens (1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 14, 15; 12 shares the
    Papers route), 1 embedded view (4), 2 screens behind placeholder routes (13, 17), and 1 screen
    cut (16).";
  - the intro line "as of `d3aa419`, Dec 6" and the endpoints row "(teacher and admin screens
    pending)" go stale: change the first to "as of this change (Dec 7)" and the second to "the
    screens on `main` use the auth, student, teacher, admin wordings / users and admin papers
    endpoints".
- `docs/integration-checklist.md` X7: status mentions screens 11 and 12 in this MR.

## Alternatives

- **Multi-row upload** (spec row 12 as written): saves waiting between papers, but needs per-row
  status and sequential sending, and every row ends at a different Assign pages page anyway.
  Rejected for now.
- **Upload progress bar** (XHR with `upload.onprogress`): real progress for a 40 MB pair on slow
  Wi-Fi, but a second request path beside `api`/`unwrap`. Rejected; the elapsed-seconds counter
  and the note say it's working.
- **Publish from the list**: rejected (decision 3).
- **Per-paper polling** (`GET /papers/{id}` every 2 s, as the handoff suggests): rejected
  (decision 2); one list call covers all papers.

## Risks (and what we accept)

- **No delete or rename**: a typo stays forever. The "Will be added as" line is the guard.
  Backend gap (Khayyum, already listed as deferred in `admin-ingestion.md`); mention in the MR.
- **Upload time**: transfer time plus up to 45 s of server work. nginx allows 100 MB bodies and
  buffers the body before passing it on, so the 45 s fits under nginx's default 60 s read
  timeout; a slow VM might not. Khayyum's VM check (time the Kedah 2025 upload) decides it.
- **Raw job error codes** ("GiveUp: daily_cap") appear in Details for a failed paper. Shown, not
  hidden; the Extraction check explains more.
- **Links to placeholders**: Assign pages and Extraction check are placeholders until their own
  MRs. After an upload the admin lands on the Assign pages placeholder.
- **Polling while the tab is hidden**: keeps going every 3 s while anything is extracting. One
  small request; accepted.
- No frontend test runner; checks are `npm run build` and the browser.

## Detailed implementation

- New: `frontend/src/pages/admin/Papers.tsx` (page and `UploadForm`).
- Changed: `src/api/schema.d.ts` (regenerated), `AdminSection.tsx`, `styles.css`,
  `frontend/README.md`, `docs/spec.md`, `docs/integration-checklist.md`.
- Reuses `ConfirmButton` (!42), `FullPageMessage`, `components/time.ts`.

### Setup for the checks (demo stack)

- Rebuild the stack from `main` so the backend has the ingestion routes. Locally we run it as
  `docker compose -p spmpractice up --build -d` (`-p` names the project; keep the same name every
  time or you get fresh, empty volumes; the README's plain `docker compose up --build` works too).
- **Model mode**: the stack defaults to `MODEL_PROVIDER=mock` (`docker-compose.yml`). In mock mode
  the ingestion worker uses canned replies, so an extraction **succeeds** without Vertex and costs
  nothing. If your `.env` sets `MODEL_PROVIDER=vertex`, every run below is real and paid: switch
  it back first.
- Sign in as `admin@demo.test` (password `DEMO_PASSWORD`). The demo paper ("SPM Flow demo 2026",
  7 marks) is `published`.
- Two small PDFs for uploading (any PDFs, e.g. print two pages to PDF). For check 6, a renamed
  non-PDF file (e.g. a `.txt` renamed to `.pdf`).
- **Start an extraction** on an uploaded paper from the browser console (page map body: exactly
  the keys "1"–"8", pages within each PDF's page count; JSON content type required):
  ```js
  const id = 2; // the uploaded paper's id
  const m = Object.fromEntries([1,2,3,4,5,6,7,8].map(n => [n, { question_pages: [1], scheme_pages: [1] }]));
  await fetch(`/api/admin/papers/${id}/page-map`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(m) });
  await fetch(`/api/admin/papers/${id}/extract`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
  ```
  In mock mode the paper is `extracting` for about 30–60 s, then `needs_check` with "[mock]"
  content.
- **A `failed` paper**: upload a second paper ("Failtown 2026"), save its page map as above, then
  delete its question PDF inside the container before starting:
  `docker compose -p spmpractice exec backend rm /data/papers/<id>/question.pdf`, then the extract
  call. The job gives up with `pdf_missing`: the paper becomes `failed`, `job.error` "GiveUp:
  pdf_missing".

### Done when

1. `/admin` lists the demo paper with "Published", its date and marks, **Open** and **Unpublish**.
2. **Unpublish** asks in place; confirming shows "Unpublished SPM Flow demo 2026 · 4551/2." with
   focus there, and the row becomes "Unpublished" with **Publish again**. As a student, the paper
   is gone from the library. **Publish again** brings it back.
3. Starting a mock extraction on "Testland 2026" shows "Extracting…" with the job's progress;
   the list refreshes every 3 s (network tab) and stops once it reaches "Needs check", which shows
   **Check**.
4. "Failtown 2026" shows "Extraction stopped", "Stopped (GiveUp: pdf_missing). Open the paper for
   details." and **Open**.
5. (Do this before 3.) Uploading two PDFs as "Testland 2026" shows "Will be added as: Testland 2026 · 4551/2", the
   counting "Uploading… N s" button, then lands on the Assign pages placeholder; back on `/admin`
   the paper is listed as "Needs pages" with its page counts and **Assign pages**.
6. Uploading the same source and year again shows the server's duplicate message in the form; a
   non-PDF shows the `not_a_pdf` message; a blank source or a missing file shows the local
   message without sending anything; pressing Upload twice with the same mistake announces it
   both times.
7. Starting an upload and switching to Accepted wordings before it finishes leaves you there;
   the paper appears on `/admin` afterwards.
8. At 375px the table scrolls inside its card and the upload fields are one column.
9. `npm run build` passes; backend unchanged.
