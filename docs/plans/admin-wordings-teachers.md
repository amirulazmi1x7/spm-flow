# Admin: accepted wordings and teacher approvals (screens 14 and 15, `frontend/`)

Status: design agreed Dec 6 (Amirul), goldfish-tested Dec 6 ("ready after small fixes", all
applied), not yet built. Owner: Amirul.
Reviewer: Hazim (both backends are his: `reviews/` and `auth/`). Frontend only: no backend change.
No mock-ups exist for either page; this spec is the design.

## Problem

`/admin/wordings` and `/admin/teachers` are placeholders. Without them:

- A wording a teacher suggests when awarding a point (!40) stays **pending** forever. Only
  **approved** wordings reach the marking prompt for that point, so the teacher → admin → marker
  loop never closes.
- A teacher who registers stays unapproved and lands on `/pending` forever.

Backends on `main` (admin only; others get 403):

| Endpoint | What it does |
| --- | --- |
| `GET /api/admin/accepted-wordings?status=pending\|approved\|rejected` (default `pending`) | `AcceptedWordingOut[]`: `{ id, wording, status, point: { scheme_point_id, code, text (printed wording), paper: PaperRef, question_number, sub_question_label, sub_question_prompt }, suggested_by_email \| null, review_request_id \| null, created_at, decided_at \| null }`. Pending oldest first; approved / rejected newest decided first. `wording` is the exact stored text (it starts as student text): show it as **plain text** |
| `POST /api/admin/accepted-wordings/{id}/decision` body `{ decision: "approve"\|"reject" }` | **200** the updated `AcceptedWordingOut`. **409** `already_decided` "This wording has already been decided." **404** "This wording was not found." |
| `GET /api/admin/users?role=teacher` | `AdminUserOut[]`: `{ id, email, role, approved, created_at }`, oldest first |
| `POST /api/admin/users/{id}/approve` | **200** `AdminUserOut`. Approving an approved teacher changes nothing (still 200). **409** `not_a_teacher` "Only teacher accounts need approval." **404** "This account was not found." The backend reads the account on every request, so the next API call is allowed; the **frontend** reads `/api/auth/me` once per page load, so a teacher already on `/pending` gets in on their next page load (reload, or signing in again) |

Timestamps are UTC without an offset: use `utc`, `shortDate`, `shortDateTime` from
`frontend/src/components/time.ts`.

## Decisions (agreed Dec 6)

1. **Every decision asks for an inline confirm** in its own row, because none can be undone
   from the app (no un-approve endpoint for teachers; a wording decision is final).
2. **Accepted wordings: Pending / Approved / Rejected tabs, one fetch per tab**, tab in the URL.
   Each card shows the suggested wording **next to the point's printed wording**. No counts on
   the tabs. The source review request is shown as text ("from review request #5"): admins can't
   open teacher pages.
3. **Teacher approvals: pending teachers (with Approve) on top, approved teachers below**,
   read-only, from one fetch of `?role=teacher` split in the browser.
4. **One spec, one MR**, Hazim reviewing; the confirm row is one shared component.

## Technical plan

### Shared rules for both pages

- **Root**: each page is wrapped in `<div className="admin-page">` (around everything, including
  the `h1`).
- **Point label** (wordings): `pointLabel(p) = `${p.question_number}${p.sub_question_label} ${p.code}``
  (e.g. "1c F1"); the card header adds the paper: `${p.paper.source} ${p.paper.year} · ${pointLabel(p)}`.
  A local helper in `AcceptedWordings.tsx` (the teacher `pointName` takes a different type).
- **`short(text)`**: collapse runs of whitespace to one space and trim; if longer than 40
  characters, `slice(0, 40).trimEnd() + "…"`.
- **Errors**: `unwrap` turns every failure into `ApiError(status, code, message)` with a
  readable message (status 0 → "Can't reach SPM Flow…", 5xx → "Something went wrong…", 4xx → the
  server's message). So every error shows `err instanceof ApiError ? err.message : <fallback>`;
  the fallbacks below only cover non-`ApiError` throws. A 401 (session expired) or 403 shows its
  message like any other error; signing in again is the user's step.
- **Live regions**: each page always renders one `<p className="flag" role="alert">` and one
  `<p role="status" tabIndex={-1}>` (empty when there is nothing to say; `.flag:empty` hidden),
  above the list. A decision clears both before it starts. Both clear on tab change. With several
  confirms open, the latest result wins.
- **Quiet re-fetch**: the load effect depends on `[tab, reload]`; bumping the `reload` counter
  re-fetches **without** going back to the loading state (the list, alert and status stay until
  the new data arrives). Only the first load and a tab change show "Loading…".

### Shared: `ConfirmButton` (new `frontend/src/pages/admin/ConfirmButton.tsx`)

`ConfirmButton({ label, question, confirmLabel, onConfirm, tone })`, where
`onConfirm: () => Promise<boolean>` (true = done; the parent handles every error itself and
**never throws**) and `tone: "primary" | "quiet"`:

- **Idle**: `<button className={tone === "quiet" ? "btn sm quiet" : "btn sm"}>{label}</button>`.
- **Asking**: the button is replaced in place by
  `<span className="confirm" role="group" aria-label={question}>` holding the `question` text, a
  confirm button and **Cancel** (`btn sm quiet`). The confirm button is `btn sm` for a primary
  action and `btn sm warn` for a quiet one (Reject). Focus moves to the confirm button. Cancel
  returns to idle and puts focus back on the original button.
- **Saving**: both buttons disabled; the confirm button reads "Saving…". `onConfirm` runs in
  `try { ok = await onConfirm() } finally { … }`: if `ok` is false (an error), it returns to idle
  and focuses the original button. If `ok` is true it does nothing more: the parent removes or
  re-renders the row and moves focus to the status line.

### Screen 14: Accepted wordings (`/admin/wordings`, new `pages/admin/AcceptedWordings.tsx`)

- `h1` **Accepted wordings**; sub line "Teachers suggest these when they award a point. Approved
  wordings are accepted by the marker for that point from then on; answers already marked don't
  change."
- **Tabs**: `nav.subtabs` with `aria-label="Wording status"` and three plain `Link`s: **Pending**
  (`/admin/wordings`), **Approved** (`?status=approved`), **Rejected** (`?status=rejected`). The
  tab comes from `useSearchParams`; any other value is treated as Pending (the URL is left as it
  is). The active link gets `className="on"` and `aria-current="page"`, as on the teacher queue.
- **Load**: on mount and on every tab change, first set the state to loading (so the previous
  tab's list and buttons disappear), then
  `api.GET("/api/admin/accepted-wordings", { params: { query: { status } } })`, ignoring a response
  for a tab no longer shown (`cancelled` flag in the effect). Loading: `p.muted` "Loading
  wordings…" under the tabs (the tabs stay usable). Error: the message in a card.
- **Empty**: Pending "No wordings waiting. Teachers suggest them when they award a point.";
  Approved "No approved wordings yet."; Rejected "No rejected wordings."
- **List**: `ul.wording-list`, one `li.card` per wording:
  1. Header: **{paper} · {pointLabel}** (bold).
  2. `div.compare` (two columns, one under 720px):
     - `.tiny.muted` "Printed wording", then `point.text`.
     - `.tiny.muted` "Suggested wording", then `wording` in a `blockquote` as a plain React text
       child (never `dangerouslySetInnerHTML`).
  3. `<details>` with `<summary>Question</summary>` and `point.sub_question_prompt`
     (`white-space: pre-line`).
  4. Meta line (`.small.muted`): `Suggested by ${suggested_by_email ?? "a teacher (account removed)"} on ${shortDateTime(utc(created_at))}`,
     then ` · from review request #${review_request_id}` when not null, then for decided ones
     ` · Approved on ${shortDate(utc(decided_at))}` (or Rejected).
  5. Pending only, `div.row`: `ConfirmButton` label "Approve", tone primary, question
     `Approve "${short(wording)}" for ${pointLabel}?`, confirm label "Approve"; and
     `ConfirmButton` label "Reject", tone quiet, question `Reject "${short(wording)}" for ${pointLabel}?`,
     confirm label "Reject".
- **`decide(w, decision)`** (the `onConfirm`), returns `Promise<boolean>`:
  - 200: remove the card from the list; status text `Approved "${short}" for ${pointLabel}.` or
    `Rejected "${short}" for ${pointLabel}.`; focus the status line; return true.
  - 409 `already_decided`: alert with the server message; bump `reload` (the card disappears from
    Pending when the new list arrives); return false.
  - 404: alert with the server message; remove the card; return false.
  - Anything else: alert with the error message (fallback "Couldn't save the decision."); return
    false.

### Screen 15: Teacher approvals (`/admin/teachers`, new `pages/admin/TeacherApprovals.tsx`)

- `h1` **Teacher approvals**; sub line "Teachers who register wait here until you approve them.
  They get in on their next page load after approval."
- **Load**: `api.GET("/api/admin/users", { params: { query: { role: "teacher" } } })`, effect
  deps `[reload]`. First load: `FullPageMessage` "Loading teacher accounts…" (a single fetch; the
  quiet re-fetch never shows it). Error on first load: the message in a card.
- **Waiting for approval** (`section aria-labelledby`, `h2`): teachers with `approved === false`,
  in server order (oldest registered first), in `div.card.table-scroll` > `table.list.admin-table`
  with a visually hidden caption "Teachers waiting for approval" and `th scope="col"`:

  | Column | Content |
  | --- | --- |
  | Email | `email` |
  | Registered | `shortDateTime(utc(created_at))` |
  | `<span className="visually-hidden">Action</span>` | `ConfirmButton` label "Approve", tone primary, question `Approve ${email} as a teacher? They will see the answers attached to review requests.`, confirm label "Approve" |

  Empty: card "No teachers are waiting."
- **Approved teachers** (`section`, `h2`): `approved === true`, the same table without the action
  column (caption "Approved teachers"). Empty: card "No approved teachers yet."
- **`approve(u)`**:
  - 200: replace the user in the loaded list with the response and re-split (they move to
    Approved, in server order); status `Approved ${email}.`; focus the status line; return true.
  - 404 or 409: alert with the server message; bump `reload`; return false.
  - Anything else: alert with the error message (fallback "Couldn't approve this account.");
    return false.

### Styles (`styles.css`)

- `.wording-list { list-style: none; margin: 0; padding: 0 }`, `.wording-list > li + li { margin-top: 12px }`.
- `.compare { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 8px 0 }`, and in a
  **new** `@media (max-width: 720px)` block right after it: `.compare { grid-template-columns: 1fr }`.
- `.admin-page blockquote` with the same rule as `.teacher-review blockquote`.
- `.confirm { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 6px }`.
- `.admin-table { min-width: 480px }` (so the table scrolls inside its card at 375px).
- `.flag:empty { display: none }`.

### Routes and docs

- `pages/admin/AdminSection.tsx`: `wordings` → `AcceptedWordings`, `teachers` →
  `TeacherApprovals`. Tabs unchanged. Papers, extraction and jobs stay placeholders.
- `frontend/README.md`: add the admin pages to the page list.
- `docs/spec.md`: rows 14 (Accepted wordings) and 15 (Teacher approvals): in the Mock-up column,
  after "No mock-up yet", add "; plan `docs/plans/admin-wordings-teachers.md`" (as rows 7, 9, 10).
- Out of scope: `Pending.tsx` says "You can sign in again once it has been approved", which stays
  true (a reload also works).

## Alternatives

- **No confirm** (one click): faster, but approving a wording changes marking for every future
  answer on that point, and approving a teacher exposes student answers. Rejected.
- **One fetch of all wordings with counts**: needs three calls (the endpoint filters by one
  status). Not worth it.
- **Approve and reject teachers**: no reject endpoint exists. Out of scope.

## Risks (and what we accept)

- A stranger who registers as a teacher stays pending forever (no reject or delete). **Backend
  gap (Hazim)**, mentioned in the MR.
- Approving a wording doesn't re-mark old answers; the sub line says so.
- The decided tabs can't show who decided (`decided_by` isn't in the API).
- Live regions that change text are announced by most screen readers; regions mounted with their
  text often aren't, which is why both are always rendered.
- No frontend test runner; checks are `npm run build` and the browser.

## Detailed implementation

- `frontend/src/pages/admin/ConfirmButton.tsx`, `AcceptedWordings.tsx`, `TeacherApprovals.tsx`
  (new); `AdminSection.tsx`; `styles.css`; `frontend/README.md`; `docs/spec.md`.

### Setup for the checks (demo stack)

- Sign in as `admin@demo.test` (password `DEMO_PASSWORD`).
- Wordings: the local stack has one pending wording from testing !40 ("regular training" for 1c
  F1). Add two more as `teacher@demo.test`: award two waiting review requests with "Also suggest
  this wording" ticked, one with the wording `<b>x</b>` (for check 5). On a fresh stack, first
  create review requests as in `docs/plans/teacher-review.md`.
- Teachers: `pending.teacher@demo.test` is seeded unapproved. For a second one, go to `/signin`,
  choose **Register** and tick "I am a teacher (an admin approves teacher accounts)".

### Done when

1. `/admin/wordings` shows each pending wording with the printed and suggested wording side by
   side, the question in a collapsed `details`, and the meta line.
2. **Approve** opens the confirm in the row with focus on its confirm button; **Cancel** returns
   to the button with focus; confirming removes the card, shows `Approved "…" for 1c F1.` and
   moves focus there. The **Approved** tab (URL `?status=approved`) lists it with "Approved on …".
3. Rejecting a second wording (its confirm button is the warn colour) puts it under **Rejected**.
4. With the Pending tab open in two browser tabs, approving a card in one and then in the other
   shows "This wording has already been decided." and the card disappears.
5. The wording `<b>x</b>` shows the tags as text.
6. `/admin/teachers` lists `pending.teacher@demo.test` under Waiting and `teacher@demo.test` under
   Approved; approving (with the confirm) moves it to Approved and shows `Approved pending.teacher@demo.test.`
7. A browser signed in as that teacher and sitting on `/pending` reaches `/teacher` after a reload.
8. Empty states show on an empty tab and when no teacher is waiting.
9. At 375px the comparison is one column and the teacher tables scroll inside their cards.
10. `npm run build` passes; backend unchanged.
