# Member document: Amirul (azmi3)

## My role

I owned **everything the user sees** and the two read-only backend modules behind the first
screens:

- the frontend in `frontend/` (React 18 + TypeScript, Vite): one app with student, teacher and
  admin sections,
- the typed API client generated from `backend/openapi.json`,
- the paper library backend (`backend/app/papers/`),
- the practice summary backend (`backend/app/summary/`),
- the README.

Khayyum (practice, marking, paper ingestion) and Hazim (reviews, Ask, textbook search) built the
endpoints my screens call; I built each screen against their real endpoints, and against stubs
until those landed. Reece's lint and type-check jobs checked every frontend change.

## What I built

Rows refer to my rows in `docs/schedule.md` (by date). "MR" is the GitLab merge request; the
commit is the merge on `main`.

| Row | What | Branch → MR | On `main` |
|---|---|---|---|
| Dec 1 | App shell: sign in / register, `/student`, `/teacher` and `/admin` sections, each with its own layout, a role check on entry and lazy loading; API types generated from `openapi.json`; the built frontend served by nginx in Docker, proxying `/api` | `frontend/scaffold` → !12 | `51def0b` |
| Dec 2 | `papers/` backend: published papers, a paper with its questions (no scheme), page images from the data volume, replacing the stub JSON; 15 tests | `papers/real-endpoints` → !24 | `2728a5a` |
| Dec 2 | Library and Practice: question pages beside the answer boxes, autosave, Mark and Mark all written answers, status polling (every 1 s for 5 s, then every 2 s), Continue / Start fresh | `frontend/practice` → !27 | `e4588dc` |
| Dec 3 | Results: each scheme point earned, close or missed with the student's quote, the hint before the scheme point, rewrite and mark again as a new version | `frontend/results` → !28 | `391317c` |
| Dec 4 | Practice summary: `summary/` backend (chapter results, first try = lowest marked version vs. latest; 12 tests) and its screen | `summary/practice-summary` → !29 | `1d8afb4` |
| Dec 3 | Point detail: the scheme point and explanation, the textbook page pane with the linked passages, "Ask about this question" | `frontend/point-detail` → !30 | `a0c3547` |
| Dec 3 | The reason for a missed point stays hidden until the student reveals the scheme point; related textbook pages | `frontend/feedback-wording` → !37 | `3467a66` |
| Dec 4 | Request a teacher review of a point (form on Point detail) and My review requests | `frontend/review-requests` → !38 | `413d37f` |
| Dec 5 | Teacher review queue (Waiting / Decided) and Review a point (keep or award with a comment, suggest an accepted wording) | `frontend/teacher-review` → !40 | `d3aa419` |
| Dec 6 | Admin accepted wordings and teacher approvals; removed the Jobs tab we cut from scope | `frontend/admin-wordings-teachers` → !42 | `cfd5dbb` |
| Dec 5 | Admin papers list (publish / unpublish) and the upload form | `frontend/admin-papers` → !47 | `ee060b5` |
| Dec 6 | Assign pages: pick the PDF pages for each question and its scheme from thumbnails, cost estimate, Start extraction | `frontend/admin-assign-pages` → !50 | `1909ce1` |
| Dec 6 | Extraction check: correct the extracted question and scheme beside the scans, resolve warnings, re-extract one question, publish | `frontend/admin-extraction-check` → !52 | `a1a5292` |
| Dec 7 | README: what the app does, background on SPM for readers outside Malaysia, deployed URL, local run, architecture diagram, data sources, credits | `docs/readme` → !59 | `278f4e6` |

Each feature from Practice summary on has its plan in `docs/plans/` (`practice-summary.md`,
`point-detail.md`, `review-requests.md`, `teacher-review.md`, `admin-wordings-teachers.md`,
`admin-papers.md`, `admin-assign-pages.md`, `admin-extraction-check.md`).

### Main design choices

- **Types generated from the API contract.** `npm run gen:api` turns `backend/openapi.json` into
  `src/api/schema.d.ts`, and every call goes through `openapi-fetch`. When a teammate changed a
  response shape, `tsc` failed on my side instead of the screen breaking at run time.
- **One app, three sections.** Student, teacher and admin each have their own layout and role
  check and are loaded only when needed. The frontend only hides screens; the backend's role and
  ownership checks are what protect the data.
- **Marking runs as a job, so the screen polls.** Practice polls the attempt's status every
  second for 5 s, then every 2 s, and shows each sub-question's state (saved, marking…, marked,
  couldn't be marked). The answer is always saved before marking, so a model failure never loses it.
- **Hint before answer.** On a missed point the student first gets a hint; the scheme wording and
  the reason only appear when they ask for it (!37), so they can try to fix the answer themselves.
- **First try vs. after feedback.** The summary counts the first marked version of each answer
  separately from the latest, so improving an answer after feedback doesn't hide that the first
  try missed.
- **Admin sees the cost before spending.** Assign pages shows the extraction's cost estimate, and
  extraction only starts when every question has pages from both PDFs.

## AI sessions I used

All my work was done with Claude Code (Claude Opus) in the Claude desktop app. It was one long
conversation, session `40a8286b`; the app also saved earlier copies of it as `086c030f`,
`66979f42` and `014af19f`. My sessions started in the parent `Final Project` folder, not inside
the repository, so the logging hook didn't run until I noticed it on Dec 7. I exported that log by
running `.claude/hooks/log_ai.py` by hand: `ai_log/2026-12-07_11-05-06_40a8286b.md` (to Dec 7) and
`ai_log/2026-12-08_16-51-57_40a8286b.md` (to Dec 8).

| Date | What the session was for |
|---|---|
| Nov 30 – Dec 1 | Reading the spec and schedule for my part; scaffold design and build, MR !12 |
| Dec 2 – 4 | `papers/` backend (!24); a sign-in bug; Practice and Results screens |
| Dec 5 | Merging Practice (!27), Results (!28), Practice summary (!29) and Point detail (!30) |
| Dec 6 | Hint-first feedback (!37), review requests (!38), teacher review (!40), admin wordings and teacher approvals (!42) |
| Dec 7 | Admin papers (!47), Assign pages (!50), Extraction check (!52); fixing the AI log; README (!59); a first draft of this document |
| Dec 8 | This document; work on the redesign for the expo (not on `main`) |

**Other AI tools.** I used Claude Design in another session to build the mockup redesign. I did the prototyping, editing and fixing of the final front end design, based on many inspirations taken online.
I also used Canva to design our app logo.

How I worked with it:

- **Design before code.** From Practice summary on, every feature followed the repository's
  rules in `.claude/rules/` and its skills: a design discussion, a spec in `docs/plans/`, a
  goldfish test by a fresh agent that hadn't seen the discussion, a revised spec, and only then
  the build. The scaffold, Practice and Results came before I used this workflow.
- **I approved each step.** Claude proposed; I agreed or changed the design and the spec before
  any code was written. I rejected AI mockup design planned of styling the layout horizontally instead of vertically.
- **Self-critique after every proposal.** The `sycophant-challenge` rule made Claude list what
  could go wrong with its own proposal straight away.
- Claude drafted MR titles, descriptions and messages to teammates; I opened the MRs and sent
  the messages.

## How I checked the AI's work

- **Goldfish tests found mistakes before any code existed.** For example, the Assign pages spec
  said the estimate would be $0.00 in mock mode, but the backend prices the real model even then
  (about $0.57, worst case $3.44). The Extraction check spec would have reused the shared `.point`
  CSS class, changing the Results and Point detail screens too, and its Publish button would have
  stayed on "Saving…" after Publish → Unpublish.
- **Against the real backend, not the spec's memory of it.** Field names and error codes in my
  specs were checked by reading Khayyum's and Hazim's code and by calling the endpoints on the
  local stack.
- **"Done when" checks in the browser.** Each spec ends with numbered checks. I ran the app
  locally (`docker compose`, mock model, no cost) and went through them. This found bugs the build
  didn't, for example a fast double click on Save in the Extraction check sent two requests and
  one failed with a 409; it was fixed with a guard and re-checked before the MR.
  I tried using demo subject for three interface: student, teacher, and admin to feel the user experience before proceeding with more changes from the front end aspect.
- **Tests and CI.** `backend/tests/test_papers.py` (15 tests) and `backend/tests/test_summary.py`
  (12 tests) cover my backend modules; every MR passed the lint, type-check and test jobs.
- **Reading the diffs and reviews.** I read each diff and MR description before opening it, and a
  teammate reviewed and approved every one.
- **Secrets.** No keys, passwords or `.env` files in my diffs; the demo password is never written
  into a file.

## Limits and open items

- **Mostly checked locally in mock mode.** The mock model only gives hits and misses, so close,
  misspelt and teacher-awarded rows were checked with hand-edited local data. Checks on the VM
  with the real model are in the team's `docs/integration-checklist.md`, and some rows there are
  still "VM: not run".
- **Assign pages worst case is above the daily ceiling.** A large paper's worst-case extraction
  estimate ($3.44) is above the site's $3.00 daily spending ceiling, so one paper could pause
  extraction for the day.
- **Teacher and admin screens** were checked on the demo data only, not with many requests or
  papers.
- **The redesign** (new look for the expo, `docs/mockups/html/DESIGN.md`) is on its own branch
  and is not part of what is on `main` at the deadline.
