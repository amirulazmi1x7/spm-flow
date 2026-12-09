# Integration checklist

**As of `main` at `8a5837e` (Dec 6, 14:16 CST); review-request and teacher
rows re-checked at `d3aa419` (pipeline #148).** This file holds the team's
only evidence table and the final walkthroughs. What the app does is in
[`docs/spec.md`](spec.md); this file says how far each part is proven. Owner of
this file: Khayyum. Update a row only with evidence (commit, pipeline, log or
date), and move the "as of" line when you re-check.

**Marking configuration X1 refreshed Dec 8:** the frozen settings and all four
development runs are in [the dev handoff](../eval/runs/dev/README.md) and
[the spec](spec.md#marking-configuration). This update does not sign off the
remaining walkthrough rows, the held-out run or the VM's environment settings.

**Rules**

- **Status values:** *not run*, *passed*, *failed*, *blocked* (with the
  reason). *Passed* needs the evidence written in the row.
- **Environments:** *local-isolated* is a separate compose project with its
  own database and files volume. Use the existing trial PDFs for uploads. Never
  use the working database or `content/section-a/live`, and leave the five
  reviewed papers untouched. *VM* is the deployed app.
- **A row that needs the VM stays pending until it is done on the VM.** A local
  run does not prove the VM.
- **A direct API test does not prove the screen.** Record it as "API only".
- **No paid run without Khayyum's approval.** All model calls share the
  $3.00 rolling 24-hour site ceiling.
- **Human acceptance review** (fair marks, useful feedback, the student flow)
  is a separate checklist:
  [Deferred human acceptance review](plans/feedback-and-cache.md#deferred-human-acceptance-review).
  Saving it is not sign-off.

## 1. Evidence by feature

**Recorded runs** (from plans and AI logs; only counts, dates and revisions
were extracted). None of them tests the latest `main` or the VM:

| ID | When | Tested revision | Result | Source |
|---|---|---|---|---|
| L1 | Dec 1 | Skeleton (revision not recorded) | `docker compose up` brought all 5 containers to healthy | `ai_log/2026-12-01_10-28-31_857837f2.md` |
| L2 | Dec 5, 22:48 | `b9cf3b6` (marking limits) | Full backend suite including MySQL: 449 passed, 2 skipped (SQLite-only variants) | `ai_log/2026-12-05_22-48-07_3579c84b.md` |
| L3 | Dec 5, 23:55 | `main` at `c93b9d5` | Full backend suite: 451 passed, 2 skipped (MySQL configuration not recorded) | `ai_log/2026-12-05_23-55-05_cdb89a83.md` |
| L4 | Dec 6, 12:30 | `admin-ingestion` at `d8c7f12` | Full suite 507 passed, 2 MySQL-only skipped. The MySQL tests also passed against a local MySQL. Real poppler on synthetic PDFs. The real Kedah 2025 PDF pair uploaded over HTTP in 9.1 s on a laptop | [Admin ingestion, "What is proven"](plans/admin-ingestion.md#what-is-proven-and-what-isnt); `ai_log/2026-12-06_12-30-00_549c2eeb.md` |
| CI | Dec 6, 14:16 | `main` at `8a5837e` | Pipeline #135: lint, typecheck, SAST, secret detection passed; backend tests 522 passed, 38 skipped (MySQL and real-poppler tests: no MySQL service or poppler in CI). Fake model only | GitLab pipeline #135 |

No recorded run of the frontend against the real backend, no recorded paid
marking run on `main`, and no VM run were found: those cells say *unknown* or
*none*.

| Feature | Implementation on `main` | Tests | Recorded local run | CI | VM | Remaining · owner |
|---|---|---|---|---|---|---|
| Accounts, roles, ownership | Backend: `auth/`, `core/deps.py` (!14, !23). Screens: sign-in and role sections; teacher approvals placeholder | `test_auth`, `test_deps`, `test_route_auth`, `test_rate_limit`, `test_admin_users`; 403/404 cases in feature tests | L2–L4 (suite) | #135 | none | Access-control matrix in `backend/tests/security/` not on `main` · Reece. Teacher approvals screen · Amirul |
| Paper library, page images | Backend `papers/` (!24); Library and Practice screens (!27) | `test_papers`, `test_files` | L2–L4 (backend) | #135 | none | Screens against real data: unknown · Amirul |
| Attempts, autosave, versions | Backend `practice/` (!7); Practice screen (!27) | `test_practice`, `test_practice_mysql`, `test_smoke_practice` | L2 (incl. MySQL) | #135 (MySQL skipped) | none | Student walkthrough S2–S4, S9 |
| Marking, polling, failures | `marking/`, `jobs/` (!25, !32); polling in Practice and Results | `test_marking_service`, `test_marking_worker`, `test_marking_schemas`, `test_job_queue`, `test_llm_gateway` | L2–L4 (fake model) | #135 (fake model) | none | Real-model marking on `main`: no recorded run · Khayyum. R1 |
| Scoring, spelling, pairing, caps | `marking/rules.py` (!25) | `test_marking_rules` | L2–L4 | #135 | — | Quality evidence only from the evaluation · Reece |
| Marking cache, spending limits | `marking/cache.py`, `llm/usage.py`, `practice/service.py`, `ask/limits.py` (!32, !33) | `test_marking_cache`, `test_marking_cache_mysql`, `test_marking_limits`, `test_ask` | L2 (incl. MySQL) | #135 (MySQL skipped) | none | R2 |
| Results, hints, reveal, explanations | Backend in `practice/` (!32); Results and Point detail screens (!28, !30); explanations from `scripts/textbook` step 08 (!26) | `test_feedback` | L3–L4 (backend) | #135 | none | Hints: no generator (page pointer shown). Pack with explanations · Hazim. S6–S7 |
| Textbook pages, linked passages | `/textbook/...`, `scheme_point_pages` (!21); pane in Point detail (!30) | `test_feedback`, `test_load_content` | L3–L4 (backend) | #135 | none | S8 |
| Practice summary | Backend `summary/` and screen (!29) | `test_summary` | L3–L4 (backend) | #135 | none | S10 |
| Review requests, teacher decisions | Backend `reviews/` (!11, blank-text check !39). Screens 7 (!38), 9 and 10 (!40) | `test_reviews` | L3–L4 (backend) | #148 | none | Screens not walked through yet. T1–T4 |
| Accepted wordings | Backend (!23), approved wordings in the marking prompt. Screen: placeholder | `test_accepted_wordings`, `test_marking_service` | L3–L4 (backend) | #135 | none | Screen 14 · Amirul. T5 blocked |
| Ask, study pages | Backend `ask/` (!22, !33); in Point detail (!30) | `test_ask`, `test_ask_checks`, `test_study_pages` | L3–L4 (backend) | #135 | none | S8 |
| Admin upload → publish | Backend `ingestion/` (!34). Screens: placeholders or no route | `test_admin_papers`, `test_page_map`, `test_pdf`, `test_smoke_admin_ingestion`, `test_admin_ingestion_mysql` | L4 (incl. MySQL, real poppler, real upload) | #135 (MySQL and poppler skipped) | none | Live extraction via this path: never run. Screens 11–13, 17 · Amirul. VM check · Khayyum + Reece. A1–A9 |
| Extraction leases, retries, resume | `extract_handler.py`, `extract_job.py`, `jobs/queue.py` (!34) | `test_extract_handler`, `test_extraction_job`, `test_job_queue`, `test_admin_ingestion_mysql` | L4 | #135 (MySQL skipped) | none | R3 |
| Content-pack loading | `load_content`, `export_content_pack.py` (!17, !21, !32) | `test_load_content`, `test_load_content_mysql`, `test_content_pack` | L2 (incl. MySQL) | #135 (MySQL skipped) | unknown | Final pack · Hazim (+ Khayyum). Loaded on the VM · X4 |
| Evaluation | Helpers `marking/evaluation.py` (!36); format and validator (!35). Runner, cases, results and `docs/evaluation.md` currently absent from `main` | `test_marking_evaluation`, `test_eval_cases` | none (no paid runs) | #135 | — | X1, X2, X10 |
| Deployment, CI | CI: lint, typecheck, backend tests, SAST, secret detection. Deploy section of `.gitlab-ci.yml` commented out | — | L1 (compose, Dec 1) | #135 | VM existence/access and deployment await Reece's confirmation | X3–X5 · Reece |

## 2. Walkthroughs

Run each row in *local-isolated* first, where useful, then on the VM.
*Status* records both, e.g. "Local: passed (date, revision) · VM: not run".

### Student

| ID | Action | Expected | Environment | Owner | Evidence / result | Status |
|---|---|---|---|---|---|---|
| S1 | Sign in as the synthetic student | Lands on the paper library with the published papers | Local-isolated → VM | Hazim (auth), Amirul (screen) | | Local: not run · VM: not run |
| S2 | Open one of the five real papers and start | Question pages left, answer boxes right, spellcheck off | Local-isolated (pack copy) → VM | Amirul; pack: Khayyum + Hazim | | Local: not run · VM: not run |
| S3 | Type answers, no save button | Saved automatically; no error | Local-isolated → VM | Khayyum | | Local: not run · VM: not run |
| S4 | Leave, return through "Continue …" | Text still there; still one active attempt | Local-isolated → VM | Khayyum | | Local: not run · VM: not run |
| S5 | Mark one sub-question, then Mark all written answers | One job each; status polls marking… → marked | VM (real model, approved spend) | Khayyum | | VM: not run |
| S6 | Read Results | ✅ with quote; ⚠️ with expected wording or spelling; ❌ hint first; marks per sub-question | VM | Amirul, Khayyum | | VM: not run |
| S7 | Reveal a missed point; open its explanation | Full scheme point after the hint; explanation with no model call | VM | Khayyum, Amirul | | VM: not run |
| S8 | Point detail: textbook pane, Study this topic first, Ask | Right printed page and passages; study pages without the scheme; Ask answers with cited sentences or "I couldn't find this in your textbook" | VM | Hazim, Amirul | | VM: not run |
| S9 | Rewrite a marked answer and mark again | Version n + 1; earlier version and verdicts kept | VM | Khayyum | | VM: not run |
| S10 | Open the practice summary | By topic; first try vs. after feedback; disclaimer | VM | Amirul | | VM: not run |

### Teacher

Screens 7, 9 and 10 are on `main` (!38, !40); T5 is still blocked on the
accepted-wordings screen (14). An API-only check may be recorded but does not
pass these rows.

| ID | Action | Expected | Environment | Owner | Evidence / result | Status |
|---|---|---|---|---|---|---|
| T1 | Student requests a review of a point, with a reason | Request waiting; the mark stays | VM | Amirul (screen), Hazim (backend) | | VM: not run |
| T2 | Approved teacher opens the queue and the request | Question, answer, scheme points, AI verdict, quote and reason, passages, the student's reason | VM | Amirul, Hazim | | VM: not run |
| T3 | Teacher keeps or awards, with a comment | Decision saved; comment required | VM | Amirul, Hazim | | VM: not run |
| T4 | Student opens the point and My review requests | Decision badge and comment; an award updates the marks and the summary; AI verdict kept | VM | Amirul, Hazim | | VM: not run |
| T5 | Teacher suggests a wording; admin approves it | Later marking of that point includes the wording | VM | Amirul, Hazim | | Blocked (screen 14) |

### Admin

Use the existing trial PDFs in *local-isolated* (fresh database, mock model
for the mechanics) and on the VM for acceptance. No new "sixth paper" needs to
be collected. Screens 11–13 and 17 are not on `main`, so until they land these
rows can be checked through the API only, recorded as "API only".

| ID | Action | Expected | Environment | Owner | Evidence / result | Status |
|---|---|---|---|---|---|---|
| A1 | Upload the largest existing pair (Kedah 2025, 45 + 31 pages) | `needs_pages`, previews of every page, finishes within 45 s | Local-isolated → VM (timing counts only on the VM) | Khayyum; screen Amirul | L4 (`d8c7f12`): this pair uploaded over HTTP in 9.1 s on a laptop, API only; previews and status not recorded for this row | Local: partial (L4) · VM: not run |
| A2 | Upload the same pair again | 409 duplicate, with a warning | Local-isolated → VM | Khayyum | | Local: not run · VM: not run |
| A3 | Assign pages for Q1–8 from both PDFs | Start enabled only when every row has pages from both; estimate shown | Local-isolated → VM | Amirul (screen 17), Khayyum | | Screen 17 implemented (`/admin/papers/:paperId/pages`, plan `docs/plans/admin-assign-pages.md`); checked locally in mock mode, VM check pending |
| A4 | Start extraction | One `extract_paper` job; progress "x of 8 questions extracted" | Local-isolated (mock) → VM (real, approved spend, ≈16 requests) | Khayyum | | Local: not run · VM: not run |
| A5 | Wait for the result | `needs_check`, or `needs_pages` with a not-found question flagged | Local-isolated (mock) → VM | Khayyum | | Local: not run · VM: not run |
| A6 | Review and correct the draft; re-extract one question | Corrections saved; re-extract asks for confirmation and rewrites only that question | Local-isolated → VM | Amirul (screen 13), Khayyum | | Local (mock): corrections saved per block, re-extract confirmed and replaced only Q2's correction · VM: not run |
| A7 | Publish | Refused while the draft is invalid (e.g. a blank mark); succeeds when valid | Local-isolated → VM | Khayyum; screen Amirul | | Local (mock): refused while a rule asked for more points than exist (Publish disabled, problem listed), published once fixed; unpublish works · VM: not run |
| A8 | Student opens the new paper | Appears in the library; can be practised | VM | Khayyum, Amirul | | VM: not run |
| A9 | Unpublish | Disappears from the library; a past attempt stays readable | VM | Khayyum | | VM: not run |

### Recovery

| ID | Action | Expected | Environment | Owner | Evidence / result | Status |
|---|---|---|---|---|---|---|
| R1 | Make marking fail (record how) | "Couldn't be marked"; the saved answer text is kept; Mark again works afterwards | Local-isolated → VM | Khayyum | | Local: not run · VM: not run |
| R2 | Set the site ceiling to 0 (`SITE_DAILY_COST_USD`), then Mark, Ask and Start | 429 for each; a waiting marking job fails with `daily_cap`; extraction pauses; no new paid `llm_calls` rows | Local-isolated | Khayyum | | Local: not run |
| R3 | Restart `worker-ingestion` during an extraction | The job resumes after its lease and makes only the missing requests (saved results reused) | Local-isolated (mock) → VM | Khayyum | | Local: not run · VM: not run |
| R4 | Restart or redeploy the stack without deleting volumes | Accounts, attempts, papers and page images survive | VM | Reece, Khayyum | | VM: not run |

## 3. Release items outside the walkthroughs

| ID | Item | Owner | Depends on | Status |
|---|---|---|---|---|
| X1 | Final marking model, prompt version and thinking level selected from development evidence, recorded in the spec and handed to Reece | Khayyum | Evaluation runner, independently labelled development cases, fixed content snapshot; [four dev runs](../eval/runs/dev/README.md) | Frozen Dec 8 and implemented in this change: `gemini-3.5-flash-lite`, `marking-v2`, `minimal`. Reliability-based exception to the original award-improvement rule documented in the spec and dev handoff. Reece's held-out run (X2) and verification of VM overrides remain pending |
| X2 | Held-out run and `docs/evaluation.md` | Reece | X1 | Pending |
| X3 | VM existence and access confirmed; deploy job from `main` | Reece | — | Awaiting Reece's confirmation; no active deploy job in this repository |
| X4 | Content pack on the VM, `load_content` run, one deploy afterwards proves the data survives | Khayyum, Hazim, Reece | X3, final pack | Pending |
| X5 | CI runs the MySQL and real-poppler tests (MySQL service, `poppler-utils`) | Reece | — | Pending ([handoff](plans/admin-ingestion.md#handoffs-and-remaining-checks)) |
| X6 | Threat model `docs/threat-model.md` | Reece | — | Pending |
| X7 | Screens 11–15 and 17 on `main` (7, 9 and 10 landed in !38 and !40); reconcile the admin navigation for the out-of-scope Jobs tab | Amirul | — | 14 and 15 in !42; the Jobs tab and `/admin/jobs` placeholder removed (navigation reconciled). 11 and 12 (Papers and upload, `docs/plans/admin-papers.md`) in this MR; 17 has a placeholder route; 13 and 17 in progress |
| X8 | Human acceptance review | Reece, Hazim, Khayyum | S1–S10 on the VM | Pending ([checklist](plans/feedback-and-cache.md#deferred-human-acceptance-review)) |
| X9 | Security remediation (below) | Khayyum, with staff | — | Pending |
| X10 | Commit the required evaluation cases (`eval/cases.jsonl` or the split files, in the `eval/README.md` format, at least 15 cases including 3 or more `security` cases) and `eval/results.json` from the real-model run | Reece | The runner; the held-out run (X2) for the held-out results | Present on `main` as `eval/dev.jsonl` and the results files `eval/results-dev.json`, `eval/results-test.json`, `eval/results-pilot.json`. `eval/cases.jsonl` and `eval/test.jsonl` are git-excluded locally (held-out set kept out of the repo). Khayyum has not opened the held-out cases |

## 4. Security remediation (redacted)

Values are deliberately not reproduced here. Reece's threat model covers the
wider analysis; this is only the status of one finding.

- **Finding:** local MySQL test passwords appeared in recorded commands in AI
  logs, including historical copies in git history. Standard scanners found no
  API tokens or private keys; that does not prove no other secret is present.
  Cloud project IDs are not credentials (the course permits them).
- **Local-only copies:** the branches `backup/extraction-before-redact` and
  `backup/practice-before-redact-2` exist in Khayyum's local clone and hold
  pre-redaction history. Their existence is not evidence that they were
  pushed. Do not push, delete or rewrite them as part of this work.
- **Prevention:** a pre-push check that refuses a push adding a password in a
  URL exists on the branch `tooling/pre-push-check`. Its merge request (!10)
  was closed unmerged, so it is not on `main` and protects only clones that
  install it.

| Step | Owner | Status |
|---|---|---|
| Replace the local MySQL test credential and confirm the old value no longer works | Khayyum | Pending, not verified |
| Decide on historical cleanup with course staff: no force-push to `main`; keep the required AI logs and merge-request review evidence | Khayyum and team, with staff | Pending |
| Decide whether to bring the pre-push check to `main` | Khayyum, Reece | Pending |

## 5. Handoffs

- **Amirul:** screens 11–15 and 17 are placeholders or have no route on
  `main` (see the [screens table](spec.md#screens)). Please confirm any
  in-progress work. The Jobs screen and `GET /admin/jobs` are outside this
  submission's scope, but the admin layout still has a Jobs tab and the
  `/admin/jobs` placeholder: please reconcile the navigation.
- **Reece:** X2–X6 and X10 (commit the required cases and results). On the case format: `eval/README.md` says marking labels
  are `hit` or `miss`, while `eval/validate_cases.py` also accepts `close`;
  please settle which. Awarded-mark agreement needs a human `expected_awarded`
  label. The handoff of the final marking configuration (X1) waits on the
  dependencies listed there.
- **Hazim:** the final content pack, including explanations. No pipeline step
  generates hints, so students see a page pointer on a miss; the spec says so.
