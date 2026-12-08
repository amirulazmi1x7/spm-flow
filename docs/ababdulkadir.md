# Abdul Khayyum Abdul Kadir — Individual Contribution

Git identity: `ababdulkadir@wisc.edu`

## My role

I owned the backend platform and the marking pipeline: Docker Compose, the database schema
and migrations, the shared `core/` code, the LLM gateway, the MySQL job queue, the practice
API, real marking, trial-paper ingestion, and the spec. On the schedule this was "platform
core, marking, paper ingestion, practice backend, spec".

Most of my work was the layer the others built on. Amirul's screens call my practice and admin
APIs. Hazim's sign-in fills in the `get_current_user` dependency I wrote, his teacher reviews
reuse my mark counter, and his Ask box uses my gateway and the shared spending ceiling. Reece's
evaluation runner calls my `mark_sub_question` and my evaluation helpers.

Earlier in the project I also wrote the first draft of the proposal and mock-ups (!1), the
design notes (!3), and the team schedule (!4).

I didn't build the frontend, the papers/summary read APIs or the README (Amirul), textbook
extraction, retrieval, Ask, sign-in or reviews (Hazim), or deployment, CI, the evaluation cases
and runner, or the security tests (Reece). Where I touched their areas it was a stub, a shared
helper, a code review, or a merge conflict, and I say so below.

## What I built

### 1. Platform skeleton: Compose, schema and the API contract

**Problem.** On Dec 1 four people needed to start working in parallel, so everyone needed the
same running stack, the same tables, and a fixed API shape before any real feature existed.

**What I did.** `docker compose up` starts five containers: frontend, backend, two workers and
MySQL 8.4. I wrote the first Alembic migration with all 20 tables, startup config validation,
and the `get_current_user` / `require_role` dependencies. Then I added stub routes that return
fixture JSON, a committed `openapi.json` with a test that fails when it goes stale, and a demo
seed loaded through the same `load_content` path as the real content (safe to run twice).

**Design choice.** There is one backend image, and the API and both workers are just different
commands on that image. So the worker runs the exact marking code the API was tested with, and
there's only one Dockerfile to keep working. I also made role checks read the user from the
database on every request, so a teacher approval takes effect immediately.

**Connections.** Amirul generated his TypeScript client from the OpenAPI snapshot. Hazim
replaced my stub sign-in with real argon2 sign-in. I wrote the session-cookie lookup in
`core/deps.py` and he wrote the sign-in that creates the cookie.

Links: [docker-compose.yml](../docker-compose.yml) ·
[core/deps.py](../backend/app/core/deps.py) ·
[first migration](../backend/migrations/versions/2026_12_01_1105-fcb9ce520911_all_20_tables.py) ·
[load_content.py](../backend/app/ingestion/load_content.py) · MRs
[!5](https://git.doit.wisc.edu/cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow/-/merge_requests/5),
[!6](https://git.doit.wisc.edu/cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow/-/merge_requests/6),
[!17](https://git.doit.wisc.edu/cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow/-/merge_requests/17)

### 2. LLM gateway and usage logging

**Problem.** Marking, extraction, Ask and explanations all call Gemini. Without one entry point,
each feature would handle timeouts, retries, validation and cost on its own.

**What I did.** `LlmGateway.generate(purpose, prompt, schema, ...)` is the only way the app calls
a model. It sends a structured JSON request to Vertex AI and checks the reply against a Pydantic
schema. It retries at most once, and only when a retry can help: rate limits, server errors,
timeouts and invalid output. Every attempt, including failed ones, is written to `llm_calls` with
its tokens, estimated cost and latency, in its own transaction, so a rollback in the caller
can't erase a call we already paid for. With `MODEL_PROVIDER=mock` the same code runs with a
canned reply, which is how the whole team developed and tested without spending money.

**Design choice.** Each feature (purpose) gets its own model setting and timeout. A scanned page
needs 120 s; marking one answer gets 30 s. Error messages only record the exception class,
because a message from the model or the database could quote a student's answer.

**Connections.** Hazim's Ask box and explanations go through the same gateway. The usage log is
what the daily spending ceiling reads (section 4).

Links: [llm/gateway.py](../backend/app/llm/gateway.py) · [llm/usage.py](../backend/app/llm/usage.py) ·
[extraction pilot](extraction-pilot.md)

### 3. Trial-paper extraction (Section A of the five built-in papers)

**Problem.** The marking schemes only exist as scanned PDFs with no text layer. Typing five
papers by hand would be slow, and a wrong scheme point quietly gives students wrong marks.

**What I did.** First, a pilot on 10 varied pages measured real token counts and cost before we
committed to an approach ([extraction-pilot.md](extraction-pilot.md)). Based on that, extraction
works on one question at a time. A page map lists which PDF pages hold each of the eight Section A
questions and their schemes. For each question the job sends one request for the question pages
and one for the scheme pages, and saves each result as soon as it finishes, so a restart never
pays for finished work again. Assembly is plain code with no model call. It joins question and
scheme and flags anything that could change a mark: a scheme part with no matching sub-question,
marks that disagree, a cap ("any 2") that doesn't fit, gaps in point numbers, and alternatives or
mandatory terms that aren't in the printed text.

**Design choice.** The goal was a draft that is faster to check than typing the paper in, not a
draft we trust blindly. So the code removes an alternative it can't find in the printed text (an
invented alternative could award a mark) and leaves a blank mark blank, which blocks publishing.

**How it ran.** I filled in the page maps for the five papers myself. The live batch made 66
calls, all successful, and the AI estimated about $3 at our price table. I then checked the drafts
against the scans and corrected them, and those reviewed drafts are what the content pack uses.
They are never regenerated from the raw model output.

This is the trial-paper pipeline. Textbook extraction, chunking and retrieval are Hazim's.

Links: [ingestion/extract_job.py](../backend/app/ingestion/extract_job.py) ·
[ingestion/assemble.py](../backend/app/ingestion/assemble.py) ·
[plan](plans/section-a-extraction.md) · MR
[!8](https://git.doit.wisc.edu/cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow/-/merge_requests/8)

### 4. Practice API, job queue and real marking

This is the core of my work. The next section walks through it step by step.

**Practice (Dec 2).** Attempts (one active attempt per student and paper, plus "Start fresh"),
autosave with answer versions, Mark and Mark all written answers, status polling and results.
Marking was faked at first, so Amirul could build the screens against real endpoints early.

**Job queue.** Marking and extraction run in background workers, with MySQL as the queue. The
details are in the walkthrough below.

**Real marking (Dec 5).** The model judges each scheme point. Code checks the reply and decides
what scores. The scoring rules live in a pure `rules.py`: misspelled key terms, confusable
terms, mandatory terms, F + P pairing and caps.

**Cache and limits.** Marking the exact same inputs twice copies the earlier AI verdicts instead
of calling the model again. Each student can make 60 Mark requests per rolling 24 hours, and all
model use on the site stops at a $3.00-a-day ceiling.

**Design choice.** We used MySQL as the queue instead of adding Redis, to keep the stack to one
datastore. The cost is that leases and fencing had to be written carefully by hand. The
other main choice was splitting judgement (model) from scoring (code), covered below.

**Connections.** `count_marks` is shared with Hazim's teacher reviews, so a teacher's award is
counted with the same caps. The Ask box uses the same spending ceiling (I merged Hazim's !33
for this). The results screen Amirul built reads my result, reveal and explanation endpoints.

Links: [practice/service.py](../backend/app/practice/service.py) ·
[jobs/queue.py](../backend/app/jobs/queue.py) · [marking/rules.py](../backend/app/marking/rules.py) ·
[marking/schemas.py](../backend/app/marking/schemas.py) · [marking/cache.py](../backend/app/marking/cache.py) ·
plans: [practice](plans/practice-marking-flow.md), [real marking](plans/real-marking.md),
[cache](plans/feedback-and-cache.md), [limits](plans/marking-limits.md) · MRs
[!7](https://git.doit.wisc.edu/cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow/-/merge_requests/7),
[!25](https://git.doit.wisc.edu/cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow/-/merge_requests/25),
[!32](https://git.doit.wisc.edu/cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow/-/merge_requests/32)

### 5. Admin paper ingestion

**Problem.** An admin should be able to add a sixth paper without a developer, using the same
extraction as the built-in five.

**What I did.** The backend for the whole flow: upload two PDFs, preview the pages, assign the
page map, see a cost estimate, start one `extract_paper` job, review and correct the draft,
publish and unpublish. Uploads are checked with `pdfinfo`, and each paper gets cheap 50 dpi
previews. Only the selected pages are rendered at 150 dpi, right before extraction. Every change
to a paper locks its row first, so a correction and a publish can't interleave. Paper identity
(source, year, paper code, section) is unique, so uploading the same paper twice is refused.

**Design choice.** Extraction is a long job (16 requests). Instead of writing everything at the
end, it saves each result as it goes, and each save also renews the lease in the same
transaction. A worker that lost its lease raises `LeaseLost` and writes nothing. It also checks
the spending ceiling before each request.

**Connections.** The admin screens are Amirul's (!47, !50, !52). I wrote the screen contract in
the plan so he could build against it.

Links: [ingestion/admin.py](../backend/app/ingestion/admin.py) ·
[ingestion/extract_handler.py](../backend/app/ingestion/extract_handler.py) ·
[plan](plans/admin-ingestion.md) · MR
[!34](https://git.doit.wisc.edu/cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow/-/merge_requests/34)

### 6. Evaluation preparation, content pack and keeping the spec honest

**Evaluation helpers and dev runs.** Reece owns the evaluation: the cases, labels, runner and
the final held-out run. I prepared the marking side: the prompt version and thinking level come from settings and are
part of the cache key, and `marking/evaluation.py` provides helpers that resolve case refs,
check cases before any model call (dev split only), score results, and compare two runs. Reece's
`eval/run_eval.py` imports these. One design rule: a case whose marking failed is kept as a
failure, never counted as zero marks, so failures stay visible in the figures.
On Dec 7, as Reece asked, I ran the dev-set tuning with his runner: the 35 dev marking cases,
twice with `v1` and twice with a `v2` prompt that changes one rule. I used an isolated database and didn't
open the held-out set. That work is on the `eval/dev-baseline` branch, not on `main` yet.
([plan](plans/marking-evaluation.md), MR
[!36](https://git.doit.wisc.edu/cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow/-/merge_requests/36))

**Content pack.** The export refuses to run if the extraction database no longer matches the
reviewed snapshot, so a regenerated draft can't silently replace reviewed content. On Dec 6 I
loaded the combined pack (my papers plus Hazim's textbook) twice into a disposable MySQL. The
second load changed no rows, all 761 images matched byte for byte, and all 1,476 point-to-page
links resolved. The pack stays out of Git. A snapshot file lets whoever receives it check it.
([content-pack-verification.json](content-pack-verification.json), MR
[!43](https://git.doit.wisc.edu/cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow/-/merge_requests/43))

**Spec and integration.** On Dec 6 I rewrote [spec.md](spec.md) to match what was actually on
`main` and dropped endpoints we didn't build. I also started
[integration-checklist.md](integration-checklist.md), which records for each feature what is
proven (tests, CI, local run, VM) and what isn't yet. MR
[!41](https://git.doit.wisc.edu/cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow/-/merge_requests/41).

**Reviews and merges.** I was a named reviewer on most teammates' MRs and merged several (for
example !11–!15, !28–!31, !42, !44). Twice I resolved merge conflicts on a teammate's branch:
for !30 I kept `main`'s feedback backend under Amirul's frontend, and for !44 I merged `main`
into Reece's branch while keeping the route-auth checks.

## How the main backend flow works

Here's what happens when a student marks one answer.

1. **Save.** The answer box autosaves with `PUT /api/attempts/{id}/answers/{sub_question_id}`.
   A draft is updated in place. Once an answer has been marked, editing it creates version n + 1,
   so the earlier version and its verdicts are kept. While an answer is being marked, edits get 409.

2. **Request marking.** `POST .../sub-questions/{id}/mark` locks the attempt row, checks the
   student's daily allowance and the site ceiling, sets the answer to `queued`, and inserts a
   `jobs` row (`mark_answer`, `{answer_id}`). All of this happens **in one transaction**, so there's
   never a queued answer without a job or a job without its answer. A second click while it's
   queued returns the same job instead of making a new one.

3. **Worker claims it.** `worker-marking` runs the same backend image with
   `python -m app.jobs.worker --types mark_answer`. Each loop it first requeues jobs whose lease
   ran out, then claims one with `SELECT … FOR UPDATE SKIP LOCKED`, so two workers never wait on
   or grab the same row. The claim sets a lease (`locked_until`, 120 s for marking) on the
   **database clock**, so containers with different clocks still agree, plus a random token in
   `locked_by`.

4. **Prepare.** The handler loads the question, scheme points, examiner notes, approved accepted
   wordings and related textbook passages. If the same inputs were marked before, the cache key
   matches and the old AI verdicts are copied, with no model call. Otherwise it checks the
   spending ceiling again, since spend may have gone up while the job waited.

5. **Gateway calls the model.** The prompt puts the student's answer inside an untrusted-text
   wrapper. Gemini replies in a JSON schema where `point_id` can only be one of this
   sub-question's point codes.

6. **Code validates the reply.** Every point must appear exactly once. Verdict and issue must fit
   together. For a hit or close, the quote must actually appear in the student's answer (spacing
   is normalised but case is kept, because `TB` and `tb` are different genotypes). A bad reply
   gets the gateway's single retry. If that also fails, the job fails right away (`GiveUp`), so
   the student sees "couldn't be marked" instead of waiting.

7. **Code scores.**
   - **The model decides:** for each scheme point, hit / close / miss, what kind of issue, and
     which words of the answer it is quoting.
   - **Deterministic code decides:** whether the point is awarded. A misspelled key term never
     scores, and a misspelling that is actually another real term (glucagon / glycogen) counts as
     a wrong term. A hit still needs every mandatory term. A fact (F) only scores with an awarded
     explanation (P) through the stored pair link. Finally, caps like "any 2" are applied when
     counting marks.

8. **Save.** The handler returns an `apply` function with the writes. The worker runs it in the
   same transaction as `finish`, and `finish` only succeeds if this claim's token still holds and
   the lease hasn't expired. So if a slow worker lost its lease and the job was retried, its late
   result is rolled back instead of overwriting the newer one.

9. **Frontend reads it.** The practice screen polls `GET /attempts/{id}/status`, then loads
   `GET /answers/{id}/result`. A hit or close shows the scheme wording. A miss shows a hint first,
   and the student can ask to reveal the scheme point or read its explanation. Neither of those
   calls the model.

**Admin extraction** uses the same queue and worker code. The difference is that
`worker-ingestion` runs `extract_paper`, a long job that holds a `Lease` and renews it with every
result it saves (16 requests per paper). The model reads the scans. Code assembles the draft and
flags warnings, the admin corrects it, and publishing refuses a draft that's still invalid (for
example, a blank mark).

## How I used AI

I used Claude Code for almost all of this work. In my sessions Claude wrote most of the code,
tests and plan documents. My part was setting the scope, making the design decisions, providing
the real data (page maps, scan checks), approving paid runs, and reviewing results. My usual
pattern was:

1. **Design discussion first.** No code until we agreed on a design, which was then written into a
   plan file in `docs/plans/`. I approved or changed it, often with a list of adjustments.
2. **Implementation with tests**, as local commits I could check before pushing.
3. **`/mean-review`**, an adversarial review of the finished branch, then fixes.
4. **Push and MR** only when I said so.

### Representative sessions

| Session | What it helped produce |
|---|---|
| [12-01 10:14](../ai_log/2026-12-01_10-14-58_857837f2.md), [11:07](../ai_log/2026-12-01_11-07-56_857837f2.md) | Folder structure, settling the open schema items (F + P `pair` direction, scheme hashing), the 20-table migration |
| [12-01 13:17](../ai_log/2026-12-01_13-17-29_857837f2.md), [17:44](../ai_log/2026-12-01_17-44-18_857837f2.md) | Student stubs and the OpenAPI contract; demo seed |
| [12-01 21:59](../ai_log/2026-12-01_21-59-29_857837f2.md), [12-02 07:17](../ai_log/2026-12-02_07-17-48_857837f2.md) | LLM gateway; extraction pilot and its rerun, compared against the scans |
| [12-02 09:11](../ai_log/2026-12-02_09-11-40_857837f2.md), [16:43](../ai_log/2026-12-02_16-43-37_857837f2.md), [17:48](../ai_log/2026-12-02_17-48-31_857837f2.md) | Section A extraction design; the live batch on five papers; locking in my reviewed drafts |
| [12-02 20:23](../ai_log/2026-12-02_20-23-46_857837f2.md), [12-03 09:56](../ai_log/2026-12-03_09-56-35_857837f2.md) | Practice endpoints, MySQL queue, worker and fake marking; fixes from my review |
| [12-03 10:35](../ai_log/2026-12-03_10-35-11_857837f2.md), [10:42](../ai_log/2026-12-03_10-42-25_857837f2.md) | Debugging a secret-detection alert: moving test passwords and the GCP project ID off the command line |
| [12-05 14:59](../ai_log/2026-12-05_14-59-23_857837f2.md), [15:32](../ai_log/2026-12-05_15-32-26_857837f2.md), [16:10](../ai_log/2026-12-05_16-10-46_857837f2.md) | Real marking: design, build, then `/mean-review` and mandatory-term fixes |
| [12-05 22:21](../ai_log/2026-12-05_22-21-23_3579c84b.md), [22:38](../ai_log/2026-12-05_22-38-28_3579c84b.md), [22:48](../ai_log/2026-12-05_22-48-07_3579c84b.md) | Feedback endpoints, marking cache, content-pack export, marking limits |
| [12-05 23:30](../ai_log/2026-12-05_23-30-36_cdb89a83.md), [23:34](../ai_log/2026-12-05_23-34-32_cdb89a83.md) | Resolving the merge conflict on Amirul's !30 |
| [12-06 01:53](../ai_log/2026-12-06_01-53-48_549c2eeb.md), [12:30](../ai_log/2026-12-06_12-30-00_549c2eeb.md) | Admin ingestion design (rendering, Section A only) and implementation |
| [12-06 13:27](../ai_log/2026-12-06_13-27-31_9668fcad.md), [13:51](../ai_log/2026-12-06_13-51-14_9668fcad.md) | Evaluation preparation and its review |
| [12-06 15:40](../ai_log/2026-12-06_15-40-38_f318a79e.md), [17:23](../ai_log/2026-12-06_17-23-28_f318a79e.md) | Spec alignment and the integration checklist |
| [12-07 22:04](../ai_log/2026-12-07_22-04-15_f90e09e0.md), [22:27](../ai_log/2026-12-07_22-27-45_f90e09e0.md), [23:10](../ai_log/2026-12-07_23-10-30_f90e09e0.md) | Dev-set evaluation: `v1` baseline, the `v2` prompt, one repeat of each, and comparison with Reece's run |
| [12-07 14:14](../ai_log/2026-12-07_14-14-06_f90e09e0.md) | Drafting this document from my commits, MRs and logs |

The other logs from the same sessions (session IDs `857837f2`, `3579c84b`, `cdb89a83`,
`549c2eeb`, `9668fcad`, `f318a79e`, `f90e09e0`) are follow-ups like "push it", "check the pipeline" or
"pull main".

### Other AI tool: ChatGPT

On Dec 6–7 I also used ChatGPT for planning and coordination. The exported conversation is at
[ababdulkadir-chatgpt-planning-session.md](ababdulkadir-chatgpt-planning-session.md). A few
passages with comments about teammates were removed, and each removal is marked. I used it to:

- write the starting prompts for my Claude Code sessions (marking evaluation, spec alignment and
  this document), and get a second opinion on Claude's marking-evaluation design;
- audit the repository history and MRs for leaked secrets after our instructor's email. It found
  local MySQL test passwords in old AI logs and MR diffs, and it found that the reported "OpenAI
  key" was a false positive (`sk-` inside `flask-…`);
- plan the content-pack hand-off and run the stack locally with the mock model as an integration
  check;
- fix the merge conflict after !45 was merged before !44;
- go through the grader's interim report and turn it into actions for each owner.

## How I checked the AI's work

- **Tests on every change, including MySQL.** The queue's behaviour depends on MySQL
  (`SKIP LOCKED`, the database clock), so I ran the MySQL tests against a local MySQL 8.4 as well
  as SQLite. The full suite was at 450 passed for !32 and 507 passed for !34. At the time, CI
  pipeline #135 on `main` passed with 522 tests, although CI skips the MySQL tests.
- **Failure-path tests for the model.** The fake provider covers invalid JSON, an unknown or
  missing point, a quote that isn't in the answer, and timeouts. Queue tests cover double-claiming
  and lease expiry. For !32 we also checked that disabling the cache, the allowance or the worker
  ceiling check makes its tests fail.
- **Checking extraction against the real scans.** Claude compared the pilot output with the
  scans and reported where they differed. For the five real papers, I filled in the page maps
  myself, checked the drafts against the PDFs, and corrected them by hand. The pilot's token counts
  come from the `llm_calls` log, not estimates. On the rerun, 9 of 10 pages came back fine and
  one timed out.
- **Adversarial review.** I ran `/mean-review` on real marking, the Dec 4 branch and the
  evaluation prep, and asked for fixes before pushing.
- **Real-model smoke test.** Before opening !25 I approved a paid Vertex run that marked three
  demo sub-questions end to end (3 calls, about $0.003).
- **Repeating before deciding.** After one run, `v2` looked better, so I had both prompts rerun
  once on the full dev set before choosing. I chose `v2` for reliability, not accuracy, and the
  results README says that departs from the plan's rule of keeping a prompt only if awards improve.
- **Pushing back.** When secret detection flagged test passwords in our logs, the first fix was
  rewriting log history. I said that treated the symptom, not the cause, so we moved the values
  into `backend/.env.test` and the environment and added a pre-push check.

### What I couldn't verify

As of the integration checklist (Dec 6) and my dev runs (Dec 7), these were still open:

- As far as I know, real-model marking has only run through the evaluation runner on the dev
  set and in one smoke test. I haven't seen it run through the deployed app on the VM.
- Live extraction through the admin upload path has never run. It's tested in mock mode, and the
  upload step was tried locally with a real PDF pair.
- The final marking configuration isn't settled. With thinking set to `minimal`, `v1` couldn't
  mark two dev cases where an examiner note rejects the student's wording, and `v2` fixed that.
  Reece's one run with thinking unset didn't fail on those cases, which suggests the `minimal`
  setting is part of the cause, but one run doesn't prove it. Human award labels cover only 5 dev cases, so these runs say little about mark accuracy.
- The scoring rules are unit-tested, but how well marking agrees with a human examiner can only
  come from Reece's evaluation.
