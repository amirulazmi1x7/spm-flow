# Marking limits: per-student allowance and site spending ceiling

## Problem

`POST …/mark` documents `429 daily_limit_reached`, but marking enforces no limit. Ask has its own
limits (`ask/limits.py`), and they don't stop marking calls. The spec requires "daily limit per
student and site-wide daily cap, with a clear message" (AI pipeline, "Cost"). The marking cache only
saves repeated inputs.

## Decisions (agreed 2026-12-05)

| Setting | Value | Env |
|---|---|---|
| Per student: Mark requests per rolling 24 hours | **60** | `MARKING_DAILY_PER_STUDENT` |
| Site: total model spend per rolling 24 hours, every purpose | **$3.00** | `SITE_DAILY_COST_USD` |

- **What uses the allowance:** each Mark request, i.e. each new `mark_answer` job, counted when the
  answer is queued. A cache hit counts (unknown at request time); a job that **failed** doesn't
  (the student shouldn't pay for an outage). Repeating Mark while a job is open returns that job and
  uses nothing.
- **The site ceiling** is the sum of `llm_calls.cost_usd` over the last 24 hours, all purposes
  (marking, Ask, explanations, extraction): the same query Ask uses. It replaces Ask's $2.00 cap as the
  site-wide figure; `ask/limits.py` is Hazim's, so pointing Ask at the setting is his one-line change
  (handoff). Until then Ask pauses at $2.00 while marking pauses at $3.00.

## Behaviour

Both settings live in `core/config.py` and are passed to the backend and both workers by
`docker-compose.yml` (`x-backend-env`, same defaults), so the VM's `.env` can change them;
`tests/test_config.py` fails if a setting is missing there. "Day" is the last 24 hours, as for Ask.

**Mark** (`request_marking`), checked only when a new job would be created, after the attempt row
is locked:

1. Site spend ≥ ceiling → 429 `daily_limit_reached`, "Marking is paused for today. Your answer is
   saved; try again tomorrow."
2. The student's counted jobs ≥ allowance → 429 `daily_limit_reached`, "You've reached today's
   marking limit (60 answers). Your answer is saved; try again tomorrow."
3. Otherwise the answer is queued (unchanged).

**Mark all written** queues answers in paper order until the allowance (or ceiling) stops it, and
returns the jobs it created (unchanged shape). If it would have created at least one job but could
create none → the same 429. Blank, non-text and already marked answers are still skipped silently.

**Worker backstop.** Jobs can wait in the queue while spend rises. Before a model call (never before
a cache hit, which is free), the handler checks the ceiling again; if it is reached the job fails at
once (`GiveUp("daily_cap")`), the answer becomes `failed` and polling stops. The student then sees the
existing generic failure message; the request-time 429 is the normal, clearer path.

No migration: counts come from `jobs` (type, payload `answer_id`, status, `created_at`) joined to
`answers` and `attempts`, and from `llm_calls`.

## Weak points (accepted)

- Requests are counted, not money: a free cache hit uses an allowance slot. Counting calls instead
  would let *Mark all written* queue 30 jobs before any call is logged.
- Overshoot: jobs already queued or calls in flight when the ceiling is reached can exceed it by a
  few cents; the worker check bounds it to the calls already running.
- The attempt row lock serialises one attempt; a student marking two papers at the same instant can
  pass at "one left" twice (one extra mark).
- One shared ceiling: an admin extraction run or an evaluation run against the VM database spends the
  same budget and can pause marking for the day. Run evaluations locally.

## Tests

- 60th request accepted, 61st → 429 `daily_limit_reached` (limit lowered via env in tests);
  repeating Mark on a queued answer uses nothing; a failed job and a job older than 24 hours don't
  count; another student's jobs don't count.
- Mark all written stops at the allowance and returns the jobs created; the next call → 429; with
  nothing to queue it still returns `{"queued": []}`.
- Site spend at the ceiling → 429 "paused"; repeating Mark on a queued answer still returns its job.
- Worker: spend at the ceiling → the queued answer fails with `GiveUp: daily_cap`, no model call; a
  cache hit is still served.
