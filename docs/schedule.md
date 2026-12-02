# SPM Flow: schedule (Dec 1 – Dec 11)

Who builds what, day by day, until the final submission on **Tue Dec 8,
11:59 PM** and the expo on **Fri Dec 11**. Technical detail for every task is
in `docs/spec.md` and `docs/design-notes.md` (where they differ, the spec
wins); this document only says who does it and when.

## Deadlines

| Date | What |
|---|---|
| **Tue Dec 1, 11:59 PM** | Proposal changes merged (team table and schedule match this document) |
| **Tue Dec 8, 11:59 PM** | Final submission: app deployed, spec, evaluation, threat model, member docs, video. **Our own cut-off: last merge requests merged by 3 PM** |
| **Fri Dec 11, 5:05–7:05 PM** | Expo: two different members present, one per block; everyone evaluates other teams |

## Who owns what

| Person | Packages | Folders |
|---|---|---|
| **Abdul Khayyum** | Platform core · Marking · Paper ingestion · Practice backend · Spec | `backend/app/core/`, `models/`, `llm/`, `jobs/`, `marking/`, `ingestion/`, `practice/`, `docker-compose.yml`, migrations, demo seed |
| **Amirul** | Student frontend · Teacher and admin frontend · Papers and summary backend (read-only) | `frontend/`, `backend/app/papers/`, `backend/app/summary/` |
| **Hazim** | Textbook ingestion · Retrieval (RAG) · Ask box · Accounts and reviews backend · Video | `scripts/textbook/`, `backend/app/retrieval/`, `auth/`, `reviews/`, the Ask route; `docs/video/` |
| **Reece** | Deployment and CI · Evaluation · Security · README | `.gitlab-ci.yml`, deploy files, `eval/`, `docs/evaluation.md`, `docs/threat-model.md`, `README.md`, `backend/tests/security/` |

- **Evaluation is not owned by the marking owner.** Khayyum tunes the prompt
  on the **dev** set only and never opens the **held-out test** set (design
  notes, section 13).
- **Labelling:** Reece labels every marking case; Hazim labels about 20 of
  them independently, **without** AI drafts, for human-to-human agreement.
- **Shared files** have one owner each; ask them for changes:
  migrations and `docker-compose.yml` → Khayyum; `.gitlab-ci.yml` → Reece;
  frontend router and API client → Amirul.

## Checkpoints

| End of | The whole team can see |
|---|---|
| **Dec 1** | Skeleton on `main`: `docker compose up` starts 5 containers; `/api/health` works; route stubs return fixture JSON; frontend shell signs in against stubs |
| **Dec 2** | **Walking skeleton deployed:** the VM serves the app from `main`; practise → mark → results runs with the fake model |
| **Dec 4** | **Real end to end on the VM:** a synthetic student practises a real trial paper, Gemini marks it, results and textbook pages show. **If this is late, use the fallbacks below** |
| **Dec 6** | **Feature freeze.** Held-out evaluation run; `evaluation.md` and threat model drafted |
| **Dec 8, 3 PM** | Everything merged; pipeline green on `main`; deployed URL works |

## Handoffs

Each handoff is a merged merge request, not a message.

| What | From → To | By |
|---|---|---|
| Database schema and migrations (all 20 tables) | Khayyum → all | Dec 1 |
| Data-volume paths for page images (`core/files.py`) | Khayyum → Amirul | Dec 1 |
| Route stubs with fixture JSON (student endpoints) and the OpenAPI schema | Khayyum → Amirul | Dec 1 |
| Signatures of `get_current_user` and `require_role` | Khayyum → Hazim | Dec 1 |
| Fake model (`MODEL_PROVIDER=mock`) and demo seed | Khayyum → all | Dec 1 |
| Sub-question ID format (e.g. `sel25-2a-iii`) and the 5 paper PDFs | Khayyum → Reece | Dec 1 |
| Deploy job working from `main` | Reece → all | Dec 2 |
| Sessions and real `get_current_user` (sign-in works) | Hazim → all | Dec 2 |
| `retrieval.search` over the demo seed (keyword only is fine) | Hazim → Khayyum | Dec 2 |
| Route stubs for teacher and admin endpoints | Khayyum → Amirul | Dec 2 |
| Real practice endpoints (with fake marking) | Khayyum → Amirul | Dec 2 |
| `mark_sub_question` (fake), then real with `--model` and skip-cache | Khayyum → Reece | Dec 2 (fake), Dec 3 (real) |
| Function that recomputes `marks_awarded` from verdicts | Khayyum → Hazim | Dec 3 |
| Extracted scheme points of the 5 papers in the database | Khayyum → Hazim, Reece | Dec 3 |
| Textbook chunks and `scheme_point_pages` | Hazim → Khayyum | Dec 4 |
| Content pack on the VM, `load_content` run, one deploy tested afterwards | Khayyum + Hazim + Reece | Dec 4 |
| Review endpoints | Hazim → Amirul | Dec 4 |
| Ask endpoint and study-pages endpoint | Hazim → Amirul | Dec 5 |
| Admin upload, check and publish endpoints | Khayyum → Amirul | Dec 5 |
| Final prompt version and marking model | Khayyum → Reece | Dec 6 |
| Held-out results | Reece → Khayyum (spec), Hazim (video) | Dec 6 |

## Abdul Khayyum

Platform core, marking, paper ingestion, practice backend, spec.

| Date | Tasks | Done when |
|---|---|---|
| **Dec 1** | Update the proposal's team table and schedule to match this document. Skeleton: `docker-compose.yml` with `frontend`, `backend`, `worker-marking`, `worker-ingestion`, `mysql`; FastAPI app with `core/` (config, database, errors) and `/api/health`; signatures of `get_current_user` / `require_role`. Settle the open schema items in the spec, then write migrations for all 20 tables. `llm/` gateway with the fake model, per-purpose model setting and the `llm_calls` cost log. Demo seed. Route stubs with fixture JSON for the student endpoints. Run the **extraction pilot** on ~10 varied paper and scheme pages and record the real token counts | Proposal merged by 11:59 PM; `docker compose up` on a fresh clone starts all 5 containers; stubs answer |
| **Dec 2** | `jobs/`: claim with `FOR UPDATE SKIP LOCKED`, leases, retry limit, worker loop; tests for double-claiming and lease expiry (with Reece's MySQL CI job). Real practice endpoints: attempts (one active per paper, "Start fresh"), autosave `PUT`, answer versions, `mark` and `mark-written` (answer and job in one transaction), `status`, `result`, using the fake marking. Stubs for teacher and admin endpoints. Pick the paper-extraction model and check its price; **start the full batch for the 5 papers** | Amirul's practice screen works against real endpoints; batch running |
| **Dec 3** | Marking, in the design-notes build order: `schemas.py` and fake-model tests (valid, invalid JSON, unknown point ID, missing point, quote not found, timeout); `rules.py` with unit tests (quote check, spelling, F + P with `FP_PAIRING_STRICT`, mark counting); `build_prompt.py` with `wrap_untrusted` and the test that student text never appears outside a wrapper; `service.py`. Hand the real `mark_sub_question` to Reece. Check the 5 papers' extracted JSON against the scans; fix every `extraction_warning` | All marking tests pass in CI; the 5 papers' scheme points are in the database |
| **Dec 4** | Export the content pack (papers + Hazim's chunks); `load_content` (safe to run twice); copy to the VM with Reece. Run 20 **dev** cases on the real model and read every failure. Marking cache. Explanations and hints shown in `result` | **Checkpoint:** real end to end on the VM |
| **Dec 5** | Prompt iteration on the dev set, one change per version (`v2.md`, …), each recorded for `evaluation.md`; Flash-Lite vs. Flash; thinking off vs. low. Admin ingestion: upload rows → one `extract_paper` job each, resume from saved pages, consistency checks, duplicate warning, cost estimate, `PATCH` corrections, rerun, publish, unpublish | Admin can upload a 6th paper on the VM and publish it |
| **Dec 6** | **Feature freeze.** Hand the final prompt version and model to Reece. Fix bugs only. Update `docs/spec.md` to what was built; remove unbuilt endpoints from the API table | Spec matches the code |
| **Dec 7** | Bug fixes from the full run-through. Spec: "Changes since the first version". `docs/ababdulkadir.md` | |
| **Dec 8** | Final merges by 3 PM; check `main` pipeline and deployed URL | |

## Amirul

All frontend: student, teacher and admin screens (React + TypeScript), plus
the two read-only backend modules those screens use first, `papers/` and
`summary/`, so one person owns each slice from database query to screen.

| Date | Tasks | Done when |
|---|---|---|
| **Dec 1** | Frontend scaffold in `frontend/` (pass Reece's `tsc` lint job); one app with `/student`, `/teacher`, `/admin` sections, each with its own layout, role check on entry and lazy loading; API client and types generated from the OpenAPI schema; **Sign in / Register** screen against the stubs | Shell runs in `docker compose up`; role redirects work with stub users |
| **Dec 2** | **Paper library** ("Continue …" card, "Start fresh", empty state). **Practice**: question pages on the left, answer boxes on the right, spellcheck off, autosave, **Mark** per sub-question, **Mark all written answers**, status polling (every 1 s for 5 s, then every 2 s), per-sub-question states (draft, marking…, marked, couldn't be marked). **`papers/` backend**: published papers, paper with questions and sub-questions (no scheme), page images from the data volume | A student can type, leave, come back and mark (fake model) on the deployed app |
| **Dec 3** | **Results**: ✅ with quote, ⚠️ with expected wording or correct spelling, ❌ with hint first and "show scheme point" on request; marks per sub-question; "Rewrite and mark again" (new version). **Point detail** and **Textbook viewer** (page image, highlighted passage); "Study this topic first" link | Results and point detail work on the demo seed |
| **Dec 4** | **Request review** and **My review requests** (decision badges). **Practice summary** (by topic, first try vs. after feedback, "not enough practice yet", disclaimer) and its **`summary/` backend** (counts the first marked version of each answer; rewrites shown separately; teacher awards included). Error states: model unavailable, daily limit reached | **Checkpoint:** the full student flow works on the VM with real marking |
| **Dec 5** | **Teacher**: review queue (filter by status, empty state) and review screen (question, answer, scheme points, AI verdict/quote/reason, textbook passages, student's reason; keep/award with comment; suggest wording). **Admin**: papers list with status and progress; upload form with one row per paper and "+ Add another paper" | Teacher can decide a review end to end |
| **Dec 6** | **Admin**: extraction check (scan and fields side by side, warnings, corrections, publish); accepted wordings; teacher approvals; jobs and failures. **Ask box** on point detail. **Feature freeze** at end of day | All 16 screens reachable on the VM |
| **Dec 7** | Polish empty, loading and error states from the full run-through; help Hazim capture screens for the video. `docs/azmi3.md` | |
| **Dec 8** | Final merges by 3 PM | |

## Hazim

Textbook ingestion, retrieval (RAG), Ask box, accounts and reviews backend,
video; second labeller.

| Date | Tasks | Done when |
|---|---|---|
| **Dec 1** | `book_map/form4.yaml` and `form5.yaml` from the contents pages (sections, start pages, pages to skip, offset); verify the page offsets (Form 4 = printed + 6, Form 5 = printed + 11) on more pages; `rules.yaml` (drop every special feature); `01_render.py`; **pilot `02_extract.py`** on ~10 varied pages and check the block labels | Pilot output reviewed; offsets confirmed |
| **Dec 2** | **Start the textbook batch** (Form 4 + Form 5, resumable). `auth/`: register (student, or pending teacher), login with argon2, httpOnly session cookie, `sessions` table, logout, `me`, login rate limit; fill in `get_current_user` with Khayyum. `retrieval.search` stub over the demo seed for Khayyum | Sign-in works on the deployed app |
| **Dec 3** | `03_select_clean.py` (apply rules, strip headers/footers, join lines → Markdown per section); `04_chunk_embed.py` (section chunks of ~150–400 words, figure chunks, context headers, `bge-small-en-v1.5` via fastembed); hybrid search (BM25 + vector, combined by rank, filter by form/chapter). `reviews/`: request a review, my requests, teacher queue, detail, decision (award recomputes marks with Khayyum's function; AI verdict kept) | Search returns sensible chunks for 10 sample scheme points |
| **Dec 4** | `05_qa_report.py` (every DSKP learning standard has a chunk; counts per chapter; key terms from the schemes found; report scheme points with no supporting chunk). `scheme_point_pages` for the 5 papers; chunks into the content pack. Accepted wordings (teacher suggests, admin approves/rejects) and teacher-approval endpoints. **Label ~20 cases** for agreement, without drafts | **Checkpoint:** textbook pages show on the VM |
| **Dec 5** | Explanations per scheme point (Flash-Lite, generated at ingestion and stored). **Ask box** endpoint: wrapped question, top passages, `covered` + a list of sentences (`{text, chunk_id, quote}`), drop any sentence whose quote isn't in its chunk, refusal message, per-student rate limit, site-wide cap, cache. `study-pages` endpoint (no AI). Support Reece's retrieval evaluation (top-5 page hits) | Ask box answers with cited sentences on the VM |
| **Dec 6** | **Feature freeze.** Fix retrieval and review bugs. Plan the video: storyboard and captions (problem, user, main workflow, what the AI does, how we check it) | Storyboard agreed |
| **Dec 7** | **Record and edit the video** on the deployed app with synthetic accounts only: 1:45–2:30, captions, no secrets. `docs/mohamedsidek.md` | Video reviewed by the team |
| **Dec 8** | Commit `docs/video/demo.mp4` (≤ 50 MB); final merges by 3 PM | |

## Reece

Deployment and CI, evaluation, security, README.

| Date | Tasks | Done when |
|---|---|---|
| **Dec 1** | Create the VM (about 4 GB; check monthly cost against the $50 credit) and set billing alerts ($10, $25). Deploy job from `main` with Workload Identity Federation (P3 guide; this repository's path, branch `main`). **Evaluation:** create `eval/cases.jsonl`; start writing marking cases from the paper PDFs using the sub-question ID format | VM reachable; first cases written |
| **Dec 2** | Deploy the skeleton through the pipeline; Docker data volume that deploys never delete. CI job with a MySQL service for the job-queue tests. **20 marking cases labelled** (tags: `loose-wording`, `rejected-term`, `misspelling`, `confusable-term`, `f-plus-p`, `compare`, `shotgun`, `wrong-term-usage`, `l2-english`) | **Checkpoint:** walking skeleton deployed from `main` |
| **Dec 3** | `eval/run_eval.py`: calls `mark_sub_question` only (never the database or prompts), `--model`, cache skipped; writes `eval/results.json` with `passed`/`score` per case plus point agreement, too-generous and too-strict rates. CI **smoke test** (start the stack, `/api/health` and one real endpoint with the fake model) | Script runs on the 20 cases with the real model |
| **Dec 4** | With Khayyum: copy the content pack to the VM, run `load_content`, then test one deploy to prove the data survives. Cases: 40+ marking cases, ~15 Ask cases, ≥ 3 `security` cases, fairness pairs (polished vs. second-language English); **split into dev and held-out test**; give Khayyum the dev set only | **Checkpoint:** cases complete and split |
| **Dec 5** | Access-control tests: every admin/teacher endpoint with a student session → 403; student A → student B's data → 404; every route except sign-in, register and health has an auth dependency. **Threat model** draft: data flow, trust boundaries, every path into the model (answers, Ask questions, uploaded PDFs, textbook chunks, accepted wordings), each threat reduced or accepted. Triage SAST and secret-detection findings | Security tests pass in CI |
| **Dec 6** | **Held-out run** on Flash-Lite and Flash with the final prompt; retrieval evaluation (top-5). Write `docs/evaluation.md`: scoring, scores, failures, what changed because of them, fairness result, AI-judge caveat. Finish `docs/threat-model.md` | Results committed |
| **Dec 7** | `README.md`: what it does and for whom, deployed URL, run locally, architecture diagram, data sources (synthetic data), credits (including the ideas from the SPM Sejarah app). `docs/nazrulirwan.md` | README checked on a fresh clone |
| **Dec 8** | Pipeline green on `main`; deployed URL works; final merges by 3 PM | |

## Everyone

| Date | Task |
|---|---|
| Every day | 10-minute check-in: "What am I blocked on?" Any blocker gets a stub the same day |
| Every day | Small merge requests (one feature or fix, with a description of what changed and how it was checked); **review the same day**; rotate the named reviewer |
| Two different days at least | Claude Code sessions logged in `ai_log/` (other AI tools exported to `docs/`) |
| Dec 7 | Full run-through of the deployed app, as a student, teacher and admin; file bugs |
| Dec 7 | Member document `docs/<netid>.md`: what you built, which AI sessions, how you checked the AI's work |
| Dec 9–10 | Rehearse the 10-minute demo with a timer; choose the two presenters |
| Dec 11 | Expo: present (two different members, one per block); evaluate at least 2 teams if you presented, 5 if not, with written feedback |

## Fallbacks if Dec 4 slips

Cut in this order, and record each cut in the spec's "Changes" section:

1. Optional experiments: second-model extraction cross-check; page vs.
   section chunks; local vs. Vertex embeddings; thinking off vs. low.
2. Admin screens for accepted wordings, teacher approvals and jobs become
   simple tables (Hazim helps Amirul).
3. Admin upload of extra papers (the 5 built-in papers still work).
4. Accepted wordings (should have).
5. Ask box (should have).

Never cut: the marking checks in code, access control, failure messages, the
evaluation with its security and fairness cases.

## Still to decide

| Item | Who | By |
|---|---|---|
| Migration tool and frontend build tool | Khayyum; Amirul | Dec 1 |
| Model for paper extraction and its price | Khayyum | Dec 2 |
| VM size and monthly cost | Reece | Dec 1 |
| Marking model (Flash-Lite vs. Flash) | Evaluation results | Dec 6 |
| Expo presenters | Team | Dec 10 |
