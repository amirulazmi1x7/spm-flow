# Member document: Hazim (mohamedsidek)

## My role

I owned the **textbook side** of the app and the **student/teacher flows around marking**:

- turning the Form 4 and Form 5 Biology textbooks into searchable chunks (`scripts/textbook/`),
- textbook search (`backend/app/retrieval/`),
- sign-in (`backend/app/auth/`),
- review requests and accepted wordings (`backend/app/reviews/`),
- Ask-the-textbook and study pages (`backend/app/ask/`),
- hand labels for the marking and retrieval evaluations (`eval/agreement/`, `eval/retrieval/`),
- the demo video (`docs/video/`): storyboard, recording on the deployed app, editing.

Khayyum (platform, marking, papers ingestion) consumed the content pack, search and explanations;
Amirul (frontend) built screens on my endpoints; Reece (eval, deploy) used my labels and retrieval
results. No textbook, trial-paper or model-written content text is quoted in this document.

## What I built

Rows refer to my rows in `docs/schedule.md`. "MR" is the GitLab merge request; the commit is the
merge on `main` unless noted.

| Row | What | Branch → MR | On `main` |
|---|---|---|---|
| 1 | Book maps (`book_map/form4.yaml`, `form5.yaml`, page offsets checked on every body page), `00_check_map.py`, label lists + `rules.yaml`, `01_render.py` (page PNG/WebP + text blocks), `02_extract.py` (own Vertex client) and the 12-page pilot; ingestion spec in `docs/plans/textbook-ingestion.md` | `ingestion/textbook` → !13; `ingestion/textbook-render` (!18) | `3280812`; !18 via !21 (`a1611c8`) |
| 2a | Real sign-in: argon2 check, login rate limit (5 failures / 15 min → 429), same 401 for unknown email and wrong password | `auth/sign-in` → !14 (into `skeleton/demo-seed`) | via `skeleton/demo-seed` |
| 2b | Full extraction run, variant `blocks`, resumable: 456 of 457 kept pages valid, $9.29 incl. one retry. F5 PDF page 158 failed twice (`missing_blocks`) and is listed as missing | (run, not code) | output not committed |
| 2c | First `retrieval.search` (BM25) over the demo seed so Khayyum could start | `retrieval/search-stub` → !15, !16 | via `skeleton/demo-seed` |
| 3a | `03_select_clean.py`, `04_chunk_embed.py` (933 chunks, `bge-small-en-v1.5` via fastembed, context headers, figure chunks); hybrid search in the app (BM25 + cosine, reciprocal rank fusion, form/chapter filter, `search_textbook()`) | `ingestion/textbook-chunks` (!19), `retrieval/hybrid-search` | both via !21 (`a1611c8`) |
| 3b | Reviews: student request + my requests; teacher queue, detail and keep/award decision (marks recomputed with Khayyum's `count_marks`, AI verdict kept) | `reviews/backend` → !11 | `d0f49be` |
| 4a | `05_qa_report.py`, `06` scheme point → page links (1,476 links for 492 points), `07_pack.py` content pack | `ingestion/scheme-point-links` → !21 | `a1611c8` |
| 4b | Accepted wordings (teacher suggests, admin approves/rejects once) and teacher-approval endpoints for admins | `reviews/accepted-wordings` → !23 | `bd313c2` |
| 4c | 20 marking cases (83 points) labelled by hand as the second labeller | `eval/agreement-labels` → !49 | `d7718c3` |
| 5a | Explanations per scheme point, generated at ingestion and stored (`08_explain.py`, prompt explain-v2): 484 of 492 points, $0.30 | `ingestion/scheme-explanations` → !26 | `77d8964` |
| 5b | Ask endpoint (question wrapped as untrusted, top-5 passages, cited sentences with a quote check, refusal, per-user and site-wide limits, cache) and study-pages endpoint | `ask/endpoints` → !22; shared cost cap `ask/shared-cost-cap` → !33 | `3b3d730`, `c93b9d5` |
| 5c | Retrieval evaluation script (`09_retrieval_eval.py`) and results from 30 hand-labelled points | `retrieval/eval` → !31; `eval/retrieval-results` → !54 | `e1f94a8`, `c9da361` |
| — | Refuse spaces-only review reasons, comments, wordings and Ask questions | `reviews/blank-text` → !39 | `bc09606` |
| 6 | Video storyboard and captions (`docs/video/storyboard.md`): 13 shots on a real trial paper with the real model and seed accounts only | `video/storyboard` → !61 | `a636b56` |
| 7a | Recorded one take on the deployed app and edited it with HyperFrames (title, architecture/results and team scenes added around the screen recording): 2:21, 1080p, captions | (recording, not code) | project kept outside the repo |
| 8 | `docs/video/demo.mp4` (5.8 MB) and the video README | `video/demo-mp4` → !67 | `b7ea8be` |

### Main design choices

- **Extraction variant `blocks`.** The model labels the PDF's own text blocks instead of re-reading the
  page image, so every chunk keeps an exact page number for citations. Chosen after the pilot
  (`docs/textbook-pilot.md`); projected $10.41 vs $8.06 for the image variant, actual $9.29.
- **Own Vertex client (spec D6)** for the offline scripts, using `gcloud` credentials and no `.env`,
  so no key sits in the repo.
- **Hybrid search.** BM25 alone missed points whose wording differs from the book; adding cosine
  similarity with rank fusion raised my 10-point spot check from 6 hit / 2 partial / 2 miss to
  8 / 1 / 1. Pure function, numpy only; the app embeds queries with the same model as `04`.
- **Explanations stored, not generated per request.** Every student sees the same text, the cost is
  paid once ($0.30), and a quote check ties each explanation to a retrieved passage. Points with no
  usable passage only restate the scheme point (202 of 484) rather than add unsourced biology.
- **Ask safety.** The question and passages go in as untrusted data; an answer sentence counts as
  cited only if its quote (≥3 words) is found in a retrieved chunk; repeats come from a cache with
  no model call; limits are 5 per 10 min and 30 per day per user, plus the shared site-wide daily cost cap.

## AI sessions I used

All work was done with Claude Code. Sessions are logged in `ai_log/` (one file per prompt, named
`date_time_sessionid.md`); the ones below are mine. They span seven different days.

| Date | Session (`ai_log/` id) | What the session was for |
|---|---|---|
| 2026-11-19 | `fd20f6c0` | Proposal: read the open MR, list my part, commit and push it |
| 2026-12-03 | `c77c15a4` | Set up my progress tracker; reviews backend (row 3b) plan, two commits, MR !11 |
| 2026-12-03 → 04 | `0a4fe390` | Textbook ingestion design discussion, spec, goldfish test, revision; book maps |
| 2026-12-04 | `471d0819`, `1b4555b1` | Real sign-in (row 2a) in a separate session; cross-session messages with the ingestion session |
| 2026-12-04 | `7a2d3244` | `01_render.py`, label lists, `rules.yaml` |
| 2026-12-04 | `f5327acc` | `02_extract.py`, GCP setup on my own project, pilot (I filled the ground truth), chose `blocks` |
| 2026-12-04 | `3cbf7f38` | Full extraction run in batches with cost caps; retry of the two failed pages |
| 2026-12-04 → 05 | `4cb32ef3`, `08d238ab` | `03` + `04` chunking/embedding; hybrid search |
| 2026-12-05 | `56fa859d` | Scheme point links, QA report, content pack (row 4a) |
| 2026-12-05 | `d1334df2`, `f2550835` | Ask + study-pages endpoints; heads-up messages on shape changes |
| 2026-12-05 | `2345d1ca` | Explanations: 10-point samples, prompt v2, full run |
| 2026-12-05 | `e5e00b7d` | Retrieval evaluation script (row 5c) |
| 2026-12-05 | `95a0e9f4` | Ask on the shared site-wide cost cap after Khayyum's !32 |
| 2026-12-06 | `c905cf80`, `95261031` | Pack handover to Khayyum; refuse spaces-only text after review feedback (MR !39) |
| 2026-12-07 | `23ce7d05` | Progress reports, checking Reece's threat model (!46), 4c labelling sheet and push |
| 2026-12-07 | `2b2e285a`, `1af033cc` | Reece's agreement results; 5c labelling sheet, results commit and MR !54, this document |
| 2026-12-07 | `9ce0f9ff` | Reece's provenance request: run header for step 09 and the rerun (MR !56) |
| 2026-12-07 → 08 | `b72e0e74` | Video storyboard and captions (row 6), MR !61 |
| 2026-12-08 | `9db40743` | Video prep: dry run on the VM (sign-in, real Mark, real Ask), sub-question shortlist, HyperFrames scenes |
| 2026-12-08 | `5078e845` | Full test run on the VM, recording script, edit and render of the video |
| 2026-12-08 | `18cff516`, `18ec5818` | `demo.mp4` MR !67 and merge check; progress reports; this update |

How I worked with it:

- **Plan first.** Every task started in Plan Mode; Claude showed the plan and I approved or changed it
  before any code. Costly runs (pilot, full extraction, explanations) each needed my explicit OK, with a
  dry-run cost estimate and a `--max-cost` cap.
- **Design before code.** The ingestion feature went through the `design-discussion`, `write-spec` and
  `goldfish-test` skills; the goldfish test led to a spec revision (own Vertex client D6, embeddings
  filled by the app D7, papers load first D8).
- **One session per task**, each started from a self-contained handoff prompt, and a private progress
  file that Claude kept up to date with evidence (commits, test counts) rather than intent.
- Claude drafted MR titles/descriptions and messages to teammates; I opened the MRs and sent the messages.

## How I checked the AI's work

- **Lint and tests before every push.** `ruff check backend` (and `scripts/textbook`) and `pytest -q`
  in `backend/`, the same checks CI runs with `MODEL_PROVIDER=mock`; the scripts have their own test
  suite (166 tests by row 5c). Failures were reported with their cause: two or three tests fail on
  Windows only and were confirmed to fail on a clean `main` too. New tests use made-up text only.
- **API shapes.** `backend/scripts/export_openapi.py --check` before every push touching
  `auth/`, `reviews/` or `ask/` schemas; every shape change came with a regenerated `openapi.json` and a
  heads-up to Amirul, whose client is generated from it.
- **Textbook pilot** (`docs/textbook-pilot.md`). Before spending on the full run I marked ground truth
  for 12 pages myself and scored both extraction variants against it. This caught that many "wrong" lines
  were disagreements between my truth and `rules.yaml`, not model errors.
- **Offsets checked against the PDF**, not trusted from the plan: the Form 5 offset is printed + 10,
  not the planned + 11.
- **QA report** (`05_qa_report.py`). 456/457 pages, every map section has chunks, printed-page
  mismatches 0, mandatory key terms found 13/18; 40 scheme points with a weak best match (cosine < 0.60).
  It also answered an open question with data: 23 of the 40 weak points match a passage that
  `rules.yaml` drops, spread over several box types, so flipping one rule would fix only 4.
- **Load checks.** The pack was loaded into a scratch SQLite database after the 5 papers: second load
  adds nothing, 933 chunks embedded, and `search_textbook` returns the same top page as step 06 for
  10/10 points. Khayyum then verified the combined pack on MySQL 8.4
  (`docs/content-pack-verification.json`: 113 topics, 457 pages, 933 chunks, 1,476 links, 484 explanations).
- **Sampling before full runs.** Explanations ran on 10 points first; reading them led to prompt v2
  (no forced key-term sentence, ungrounded answers only restate the point). Of the full run, 8 points
  failed the quote check; I chose to leave them without an explanation rather than relax the check.
- **Hand labels, no AI drafts.**
  - *Marking (row 4c):* I labelled 20 dev cases (83 points) from a blind sheet without seeing the
    expected labels (`eval/agreement/hazim_labels.jsonl`, MR !49). Against Reece's labels:
    78 of 83 points agree, kappa 0.872 (`docs/evaluation.md` §4).
  - *Retrieval (row 5c):* I found by hand the textbook page that teaches each of 30 sampled scheme
    points (27 labelled, 3 have no such page) and ran `09_retrieval_eval.py`
    (`eval/retrieval/`, MR !54). Top 5, 27 cases: section chunks hit 74% (20/27), MRR 0.61;
    one chunk per page hit 74%, MRR 0.50. Section chunks rank the right page higher but show more pages.
- **Video.** Before recording, a full test run on the VM as a student and a teacher (mark 1/3, rewrite
  2/3, review request, teacher award 3/3 with the AI verdict kept, Ask with cited sentences, practice
  summary) so the take would not hit a broken screen. Claude helped plan and drive the test run;
  I clicked through the recorded take myself. After editing I checked the render frame by frame: only
  synthetic `*@demo.test` accounts, no password, no server address (a confirm dialog that showed it was
  cut; older rows on one list were painted out). The results shown (78/83 agreement, kappa 0.87,
  retrieval 74% top 5) were checked against `docs/evaluation.md` on `main`.
- **Secrets and copyright.** Diffs checked before pushing for the GCP project ID, keys and any
  `content/`, `trials/` or textbook files (all kept out of git).

## Limits and open items

- **Explanations:** 202 of 484 only restate the point (mostly points about the paper's own diagram or
  experiment); 8 points have none.
- **Missing page:** F5 PDF page 158 has an image but no extracted text.
- **Retrieval sample is small:** the 95% interval for 74% on 27 cases is about 55–87%.
- **Study pages** are one ranked list per sub-question, not per scheme point, so no scheme text is shown
  before marking.
- **Deployment:** search builds its index on the first query (~1 min) unless
  `python -m app.retrieval.index` runs first; on the VM it was run after the content pack was loaded (2026-12-08).
- **Video:** one take, so small things stay in it (the student types the US spelling "color"). The Kedah trial
  paper has no topic on its sub-questions; the practice summary falls back to linked textbook pages.
