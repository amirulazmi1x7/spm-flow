# Admin: Assign pages (screen 17, `frontend/`)

Status: design agreed Dec 7 (Amirul), goldfish-tested Dec 7 ("ready with fixes": 2 blockers,
all 17 findings applied), built Dec 7. Owner: Amirul.
Reviewer: Khayyum (the backend is his: `backend/app/ingestion/`). Frontend only: no backend change.
Mock-up: none in the repo. `docs/spec.md` row 17 describes the approved interaction sketch; this
plan follows it. Related plans: `docs/plans/admin-papers.md` (the Papers list that links here),
`docs/plans/section-a-extraction.md` ("Screens", "Page map").

## Problem

After an upload the admin lands on `/admin/papers/:paperId/pages`, which is a placeholder. The
paper stays in `needs_pages` forever: nothing in the UI can say which PDF pages hold each
question, so nothing can start an extraction. The backend for all of it is on `main`.

Where this screen sits in the flow (`AdminPaper.status`):

```
upload ──▶ needs_pages ──(Assign pages, Start extraction)──▶ extracting ──▶ needs_check ──▶ …
                ▲                                                  │
                └──────── a question wasn't found on its pages ────┘
```

Backends on `main` (admin only; others get 403). Paths start with `/api/admin/papers/{paper_id}`.

| Endpoint | What it does |
| --- | --- |
| `GET …/extraction` | `ExtractionReview`: `paper` (`AdminPaper`: status, source, year, paper_code, `question_page_count`, `scheme_page_count`, `job`); `page_map` (keys `"1"`–`"8"`, each `{ question_pages: number[], scheme_pages: number[] }`, sorted); `incomplete` (question numbers missing pages from either PDF); `estimate` (`ExtractionEstimate`, **null while `incomplete` is non-empty, and for published/unpublished papers**); `questions[]` with `number`, `question_run.state`, `scheme_run.state` (`done`, `not_found`, `failed`, `stale`, `missing`). Also `problems`, `warnings`, sub-questions: not used here. 404 `not_found` for an unknown paper |
| `PUT …/page-map` | Body: the whole map, exactly keys `"1"`–`"8"`, each row `{ question_pages, scheme_pages }` (each list at most 60). Empty lists allowed. Returns `{ page_map, incomplete }` (pages sorted, duplicates removed). **409** `paper_frozen` (published/unpublished) or `extraction_running`; **422** `page_map_invalid` ("Page map: page 9 is not in the scheme PDF (1–8)") |
| `POST …/extract` | Body `{ questions?: number[], confirm_replace?: boolean }`; this screen sends `{}` or `{ confirm_replace: true }`. **202** `StartOut { paper_id, job_id, status: "extracting", estimate }`. **422** `page_map_incomplete`; **409** `extraction_running`, `paper_frozen`, `no_pages`, `ref_prefix_clash`, or `confirmation_required` ("Extracting again may replace your corrections to Question 2. Confirm to continue."); **429** `daily_limit_reached` |
| `GET …/pages/{question\|scheme}/{n}?size=preview\|full` | A page image. `preview` (default): the 50 dpi image made at upload, fast. `full`: 150 dpi, rendered on demand (slow the first time; **503** `busy` when other renders are running). The session cookie is sent with a plain `<img>` |

`ExtractionEstimate` = `{ model, requests_to_make, requests_reused, pages_to_send, estimated_usd,
worst_case_usd, would_replace: number[], spend_last_24h_usd, ceiling_usd, basis }`. The four `_usd`
fields are **strings** ("0.09"). The estimate prices the configured extraction model
(`gemini-3.5-flash` by default) even in mock mode, so it shows a non-zero estimate while mock
runs cost nothing; only `spend_last_24h_usd` stays "0.00" locally.

Backend rules this screen relies on:
- A page may belong to several questions.
- Changing a question's pages after a run makes that run `stale`; the next extraction redoes only
  stale, missing and failed requests (`requests_reused` counts the rest).
- The map can change in `needs_pages`, `needs_check` and `failed`. It can't while `extracting`
  (409) or once `published`/`unpublished` (409).
- After a run where a question was `not_found` and nothing failed, the paper goes back to
  `needs_pages` (the Papers list says "some questions weren't found on their pages").

## Decisions (agreed Dec 7)

1. **Autosave.** Every change to the map is saved about 0.6 s after the last click, with no Save
   button. One save chain runs at a time and keeps sending until the server holds what's on
   screen. A line at the top says "Saving…", "Saved." or "Couldn't save: <message>". When the
   chain ends, the screen re-fetches `GET …/extraction` quietly to refresh the estimate and the
   run states.
2. **Thumbnails use `preview` images with `loading="lazy"`.** A **View larger** button opens one
   page at `size=full` below the grid. No full-size images in the grid.
3. **Rebuild confirmation.** If Start gets `confirmation_required`, the screen shows the server's
   message with a **Confirm and start** button (a `ConfirmButton`), which sends
   `{ confirm_replace: true }`. Before that, the `would_replace` list is shown in the Start box,
   just above the button, so it's no surprise.
4. **After a successful Start, go to `/admin`.** The Papers list already polls while a paper is
   extracting and shows the job's progress.
5. **Read-only states.** `extracting`: a notice and a link back, no grid or table editing.
   `published`/`unpublished`: the map is shown, locked, with a note.

## Technical plan

### Shared rules

- **Root**: `<div className="admin-page assign-pages">`.
- **Errors**: as the other admin screens: `unwrap` throws `ApiError`; show
  `err instanceof ApiError ? err.message : <fallback>`.
- **Three message lines** at the top, always rendered, empty when there's nothing to say:
  - `<p className="flag" role="alert">`: errors from saving and starting.
  - `<p className="small" role="status">` (the **announcer**): what the last action did. Exactly:
    - a cell click or tab switch: "Assigning: Q3 · Scheme PDF."
    - a thumbnail click: "Added page 3 to Q3 · Scheme PDF." / "Removed page 3 from Q3 · Scheme PDF."
    - nothing else is written here (save progress is not announced, so it can't overwrite these).
  - `<p className="small muted">` (no live role): the save state, "Saving…", "Saved." or empty.
    A save failure clears it and puts "Couldn't save: <message>" in the alert.
- **Paper label**: `${source} ${year} · ${paper_code}`, as on Papers.
- **Page counts**: `count(n)` = "1 page" / "N pages" / "no pages".
- **Page lists shown as ranges**: `[2,3,4,6]` → "2–4, 6"; empty → "—". A local helper
  `ranges(pages: number[]): string`.
- **Canonical map JSON**: `mapJson(m)` = `JSON.stringify` of rows "1"–"8" in order, each with
  `question_pages` then `scheme_pages`, pages sorted ascending. Local edits keep lists sorted, so
  the local map and the server's `page_map` compare equal when they hold the same pages.
- **API types**: already in `src/api/schema.d.ts` (regenerated in !47). No regeneration needed.
- **`mounted` ref** (true while mounted). No `setState`, reload or navigate after unmount.

### Loading

- `useParams().paperId` → number. Not a positive integer → treat as 404.
- `load()` GETs `…/extraction`. States: `loading` → `FullPageMessage` "Loading the paper…";
  404 → a card "This paper doesn't exist." with **Back to Papers** (`/admin`); other errors → a
  card with the error message and the same link.
- On success (`init(review)`): set `review`, `map` = a copy of `review.page_map`,
  `saved.current = mapJson(review.page_map)`, clear the save timer, `confirm`, the preview and
  the three message lines; keep the target (default Q1 · question).
- **A full reload** (after a 409 that means the status changed) calls `load()` again and then
  `init`. While reloading, the editor stays on screen until the new review arrives.

### Header

- Link **← Papers** (`/admin`) above the `h1`.
- `h1` "Assign pages", then `p.sub`: the paper label, then
  "Question PDF: {count(question_page_count)} · Scheme PDF: {count(scheme_page_count)}".
- Intro line (`p.small muted`): "For each of questions 1–8, choose the pages that hold the
  question and the pages that hold its answer scheme. A page can belong to more than one
  question. Changes save automatically."

### Read-only states

- `status === "extracting"`: instead of the editor, a card: "Extraction is running for this
  paper. Pages can't change until it finishes." and **Back to Papers**.
- `status` is `published` or `unpublished`: the table only, read-only (cells are plain text, no
  picker, no Start box), with "This paper is {published|unpublished}, so its pages can't change."
  Built-in papers (the demo paper) store their pages elsewhere, so every cell shows "—"; that's
  expected.
- Any other status: the editor. If both page counts are 0, show "This paper has no pages to
  assign." instead of the editor.

### Editor layout

- `.assign-grid` with two areas. **DOM order: the table section first, then the picker**, so the
  tab and reading order is "choose a cell, then choose its pages". On wide screens CSS places the
  picker on the left: `grid-template-columns: minmax(0, 3fr) minmax(300px, 2fr);
  grid-template-areas: "picker table"`, `.assign-table { grid-area: table }`,
  `.assign-picker { grid-area: picker }`. In the admin `@media (max-width: 720px)` block: one
  column, `grid-template-areas: "table" "picker"`.

**The page map table** (`section.assign-table`): `div.card.table-scroll` around
`table.list` (not `admin-table`: its 480px minimum would overflow the column), caption visually
hidden "Pages for each question":

| Column | Content |
| --- | --- |
| Question | "Q1"…"Q8" (`th scope="row"`) |
| Question pages | `<button type="button" className="cell">` showing `ranges(map[n].question_pages)` |
| Scheme pages | `<button type="button" className="cell">` showing `ranges(map[n].scheme_pages)` |

- The **target** is `{ question: 1–8, kind: "question" | "scheme" }`, default Q1 · question.
  Clicking a cell sets it (and so the tab, see below) and announces "Assigning: Q3 · Scheme PDF."
  The target cell has class `on` and `aria-pressed="true"`; the others `aria-pressed="false"`.
- Each cell's `aria-label`: "Q3 question pages: 6" / "Q3 scheme pages: none".
- **Run-state warnings**, from `review.questions[n-1]` (in order 1–8):
  - if `question_run.state` or `scheme_run.state` is `not_found`: "Not found on these pages last
    run. Check the pages.";
  - else if either is `failed`: "Extraction failed for this question last run. Starting again
    retries it.";
  - otherwise nothing.
  - A warned row gets class `warn`, followed by a row `<tr className="warn-note"><td colSpan={3}
    className="small flag">…</td></tr>`. The states come from the server, so the note goes away
    after the pages change and the re-fetch reports `stale`.
- Under the table: the **Start box** (below).

**The PDF picker** (`section.assign-picker`):

- Tabs: `<div className="subtabs" role="group" aria-label="Which PDF">` with two
  `<button type="button">`s, "Question PDF (N)" and "Scheme PDF (M)", the current one with class
  `on` and `aria-pressed="true"`. **The tab always equals the target's kind**: clicking a tab sets
  the target to the same question's other cell (Q3 · Question → Q3 · Scheme) and announces it;
  clicking a cell switches the tab. So the grid on screen is always the PDF being assigned.
- `p.assigning` above the grid: "Assigning: Q3 · Scheme PDF" (visible copy of the target).
- **Thumbnail grid** `ul.thumbs`, one `<li>` per page `1…count` of the current PDF:
  - `<button type="button" className="thumb" aria-pressed={inTarget} aria-label=…>` containing
    `<img src="/api/admin/papers/{id}/pages/{kind}/{n}" loading="lazy" alt="">`, "p. 3", a ✓ when
    in the target, and the **tags**: every question whose list for this PDF contains the page,
    the target's question included, as "Q1 Q2 Q3".
  - `aria-label`: "Page 3, used by Q1, Q2 and Q3" / "Page 3, used by Q1" / "Page 3, not used".
    `aria-pressed` says whether it's in the target.
  - Click → toggle the page in `map[target.question][`${target.kind}_pages`]` (kept sorted),
    announce "Added page 3 to Q3 · Scheme PDF." / "Removed page 3 from Q3 · Scheme PDF.", clear
    `confirm`, and `schedule()`.
  - An image that fails to load is hidden (`onError`); the page number and tags remain.
  - Under each thumbnail, outside its button: `<button type="button" className="btn quiet sm">`
    "Larger" (`aria-label="View page 3 larger"`).
- **Large preview**: state `preview = { kind, page, attempt } | null`. **Larger** sets it
  (`attempt` 0) and moves focus to the preview's **Close** button. It renders under the grid:
  `<figure>` with `<img key={`${kind}-${page}-${attempt}`}
  src="/api/admin/papers/{id}/pages/{kind}/{page}?size=full" alt="{Question|Scheme} PDF, page 3">`,
  caption "Question PDF, page 3", and **Close**. While the image loads: "Loading page 3…". On
  `onError` (e.g. 503 busy): "Couldn't load the large page." and a **Try again** button that sets
  `attempt + 1` (a new `<img>` and request). **Close** sets `preview` null and returns focus to
  that page's **Larger** button. Switching the tab closes the preview.

### Autosave

Refs: `mapRef` (mirrors `map` on every render), `saved` (`mapJson` of what the server last
confirmed), `timer`, `chain: Promise<boolean> | null`, `fetchSeq` (number).

- `schedule()`: clear `timer`, set it to call `flush()` after 600 ms.
- `flush(): Promise<boolean>`: clear `timer`. If `chain` is set, return it. Otherwise
  `chain = run().finally(() => { chain = null })` and return it.
- `run()`: a loop.
  1. If `mapJson(mapRef.current) === saved.current` → stop with `true`.
  2. Show "Saving…"; PUT `mapRef.current` (whatever is newest at this moment).
  3. On success: `saved.current = mapJson(response.page_map)`; go to 1 (clicks made during the
     PUT are sent next round).
  4. On error: clear "Saving…"; put "Couldn't save: <message>" in the alert; stop with `false`.
     For 409 `extraction_running` or `paper_frozen`, then do a full reload (the status changed).
     For anything else (422, network), keep `map` as it is; the next click or Start tries again.
- When `run()` stops with `true` after at least one PUT: show "Saved." and **re-fetch** (below).
- **Re-fetch**: `const seq = ++fetchSeq.current`; GET `…/extraction`; if `seq !== fetchSeq.current`
  or unmounted, ignore it. Otherwise set `review` only (never `map`, never `saved`). Errors are
  ignored (the estimate just stays "Working out…" until the next save).
- **Leaving**: a `beforeunload` listener calls `e.preventDefault()` when
  `mapJson(mapRef.current) !== saved.current` (as Practice does). On unmount, if that's true, call
  `flush()` without awaiting (best effort).

### Start box (under the table)

A `div.card.start-box`. Computed locally from `map`: `missing` = rows lacking pages in either
list. `fresh` = `review.estimate` is non-null **and** `mapJson(review.page_map) === mapJson(map)`
(the estimate is for the map on screen).

- `missing` non-empty: "Every question needs pages from both PDFs first. Missing: Q4 and Q5." and
  Start is disabled.
- Else not `fresh`: "Working out the estimate…" and Start is enabled (Start saves first and the
  server checks again).
- Else, the estimate:
  - "Estimate: {requests_to_make} requests · {pages_to_send} pages · about ${estimated_usd}
    (worst case ${worst_case_usd})."
  - if `requests_reused > 0`: "{requests_reused} saved results will be reused at no cost."
  - "Spent on the site in the last 24 hours: ${spend_last_24h_usd} of ${ceiling_usd}."
  - if `would_replace` is non-empty (`p.flag`): "This will rebuild Q2 and Q5. Corrections you
    made to them on the Extraction check will be lost."
  - if `requests_to_make === 0`: "Nothing new to extract: every result for these pages is
    already saved." plus, only when some row has the not-found note, " Change the pages of the
    questions marked "not found" first." Start is disabled.
  - Counts use singular and plural ("1 request", "2 pages").
- Then the **Start extraction** button (`className="btn"`).

**Start flow** (`start(confirmReplace: boolean): Promise<boolean>`, shared by the button and the
confirmation):

1. Clear the alert; set `starting` (the button reads "Starting…" and is disabled).
2. `await flush()`; if `false`, stop (the error is already shown).
3. POST `…/extract` with `{}` or `{ confirm_replace: true }`.
   - 202 → `navigate("/admin")` (if still mounted).
   - 409 `confirmation_required` → `confirm = err.message`.
   - 409 `extraction_running` or `paper_frozen` → alert, then full reload.
   - any other error (422 `page_map_incomplete`, 409 `no_pages` / `ref_prefix_clash`, 429
     `daily_limit_reached`, network) → alert with the message.
4. Clear `starting`; return whether it navigated.

When `confirm` is set, under the button: `p.flag` with the server's message, then
`<ConfirmButton label="Confirm and start" tone="primary" question="Start the extraction and
rebuild these questions?" confirmLabel="Start" onConfirm={() => start(true)} />`. (ConfirmButton
shows its own "Saving…" while waiting; accepted.) Any map change clears `confirm`.

### Styles (`styles.css`)

Base rules go **before** the admin `@media (max-width: 720px)` block (the one with `.compare` and
`.upload-grid`); the one-column overrides go **inside** it.

- `.assign-grid { display: grid; gap: 20px; align-items: start; grid-template-columns: minmax(0,
  3fr) minmax(300px, 2fr); grid-template-areas: "picker table" }`, `.assign-table { grid-area:
  table }`, `.assign-picker { grid-area: picker }`; in the media block `.assign-grid {
  grid-template-columns: 1fr; grid-template-areas: "table" "picker" }`.
- `.subtabs button { background: none; border: 0; font: inherit; font-size: 14px; color:
  var(--muted); padding: 6px 12px; border-radius: 8px; cursor: pointer }`,
  `.subtabs button.on, .subtabs button:hover { background: var(--brand-soft); color:
  var(--brand) }` (`.subtabs` today styles links only).
- `.thumbs { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px;
  grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)) }`.
- `.thumb { display: block; width: 100%; padding: 6px; background: var(--card); border: 1px
  solid var(--line); border-radius: var(--radius); cursor: pointer; text-align: center; font:
  inherit; font-size: 12px }`, `.thumb img { width: 100%; aspect-ratio: 1 / 1.414; object-fit:
  contain; background: #fff }`, `.thumb[aria-pressed="true"] { border-color: var(--brand);
  box-shadow: 0 0 0 3px var(--brand) inset }` (a shadow, so the focus outline stays separate),
  `.thumb:focus-visible { outline: 3px solid var(--info); outline-offset: 2px }`.
- `.cell { width: 100%; text-align: left; background: none; border: 1px solid var(--line);
  border-radius: 8px; padding: 6px 10px; font: inherit; cursor: pointer }`,
  `.cell.on { border-color: var(--brand); background: var(--brand-soft) }`.
- `tr.warn td, tr.warn-note td { background: var(--miss-soft) }`.
- `.assigning { font-weight: 600 }`.

### Routes and docs

- `AdminSection.tsx`: `papers/:paperId/pages` → `<AssignPages />` (new
  `pages/admin/AssignPages.tsx`), replacing the placeholder.
- `frontend/README.md`: add Assign pages to the admin page list.
- `docs/spec.md`:
  - row 17: Mock-up column → "Interaction sketch (approved; not in the repo); plan
    `docs/plans/admin-assign-pages.md`"; On `main` → "Implemented: `/admin/papers/:paperId/pages`";
  - the summary line under the table: 14 implemented screens (add 17), 1 screen behind a
    placeholder route (13), the rest unchanged;
  - "as of this change (Dec 7)" stays.
- `docs/integration-checklist.md` A3: status → implemented in this MR (screen 17).

## Alternatives

- **Type page ranges per cell** ("2–3, 5"): faster to build and keyboard-friendly, but the admin
  can't see the pages, and on trial papers you often need to look to know where a question
  starts. Rejected; could be added later as a shortcut.
- **A Save button**: simpler (no save chain), but easy to forget before Start or before leaving.
  Rejected (decision 1). Start still flushes first.
- **Stay on this screen after Start** and show progress here: duplicates the Papers list's
  polling. Rejected (decision 4).
- **Full-size images in the grid**: readable without clicking, but each full render takes
  seconds and the server renders one at a time (503 `busy`). Rejected (decision 2).
- **Picker first in the DOM** (matching the visual order on wide screens): tab order would go
  through up to 60 thumbnails before reaching the table that picks the target. Rejected.

## Risks (and what we accept)

- **Save ordering.** The single chain that loops until the server matches the screen is the
  guard; re-fetches are tagged so an older one can't overwrite a newer estimate. Check 4 tests it.
- **Preview images are small (50 dpi).** Enough to recognise a page's layout and question
  number, maybe not small print. **Larger** covers that.
- **Re-fetching the whole review after each save chain** sends the full draft for a
  `needs_check` paper. A few KB to tens of KB; accepted.
- **Changing pages on a `needs_check` paper** makes those questions stale and can rebuild
  corrected drafts. The `would_replace` line and the server's confirmation are the guards.
- **Another admin starts an extraction while this screen is open.** The next save or Start gets
  409 and the screen reloads into the read-only state. Until then the screen is out of date;
  accepted.
- **Assign pages is linked from the Papers list only for `needs_pages` papers.** For
  `needs_check` and `failed` papers the entry point will be the Extraction check (screen 13, not
  built). Until then the URL works directly. Accepted.
- **The estimate is not zero in mock mode** (it prices the configured model). Shown as is.
- No frontend test runner; checks are `npm run build` and the browser.

## Setup for the checks (demo stack, mock mode)

- Stack from this branch: `docker compose -p spmpractice up --build -d`, at `localhost:8080`.
  `MODEL_PROVIDER` unset means mock mode: extraction succeeds with canned replies (every question
  "found") and costs nothing.
- Sign in as `admin@demo.test`.
- Papers already in the local database (ids may differ; read them from `/admin`): **Switchton**
  (`needs_pages`, 1 + 1 pages), **Testland** (`needs_check`, 1 + 1 pages), **Failtown**
  (`failed`), the demo paper (`published`, built-in).
- **Pageton 2026**: upload a paper with multi-page PDFs (4 + 3 pages, from the scratchpad PDFs);
  it's the main test paper for checks 1–6.

## Done when

1. From Papers, **Assign pages** on Pageton opens this screen with "Pageton 2026 · 4551/2",
   "Question PDF: 4 pages · Scheme PDF: 3 pages", all eight rows "—", and
   "Assigning: Q1 · Question PDF".
2. Clicking thumbnails adds and removes pages for the target; the cell shows ranges ("1–2, 4");
   each thumbnail's tags show which questions use it; the announcer says "Added page 2 to Q1 ·
   Question PDF."; the save line shows "Saving…" then "Saved."; a reload shows the same map.
3. Clicking a Scheme pages cell switches to the Scheme PDF tab and announces it; clicking the
   Question PDF tab moves the target to the same question's Question pages cell.
4. Ten fast clicks across cells end with the server holding exactly what's on screen (reload to
   compare); the network tab shows the PUTs one at a time, never overlapping, and one GET of
   `…/extraction` after they finish.
5. With a row missing, Start is disabled and names the missing rows. With all eight complete,
   "Working out the estimate…" changes to the estimate (non-zero, since it prices the configured
   model). **Start extraction** goes to `/admin`, where Pageton shows "Extracting…" and then
   "Needs check".
6. Back on Pageton's Assign pages (now `needs_check`), changing Q2's question pages shows "This
   will rebuild Q2…"; Start shows the server's confirmation message; **Confirm and start** starts
   it and goes to `/admin`.
7. Code reading (mock mode always reports "found"): a row whose `question_run` or `scheme_run`
   state is `not_found` gets `warn` and "Not found on these pages last run. Check the pages.", and
   a `failed` one gets the failed note. Failtown is opened by URL and shows its rows (`failed`
   status, editable).
8. Opening the screen while Pageton is extracting shows the "Extraction is running" card; the
   published demo paper shows the locked table with "—" in every cell.
9. **Larger** shows the full-size page with focus on **Close**; **Close** returns focus to
   **Larger**. Keyboard only: Tab reaches every cell, the tabs and every thumbnail, Enter and
   Space toggle, and a screen reader hears the announcer lines.
10. At 375px the table comes first, scrolls inside its card if needed, and the thumbnail grid
    fits.
11. `npm run build` passes; backend unchanged.
