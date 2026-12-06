# Practice and marking flow (real endpoints, fake marking)

*Dec 3: the fake marker below was replaced by real marking; see
[real-marking.md](real-marking.md). The queue, worker and routes are unchanged, except that a
model failure now fails the job at once (`GiveUp`).*

## Problem

The student practice routes return fixture data and the worker does nothing. Dec 2 needs one real
flow on the demo seed: open a paper, start or resume an attempt, type an answer, reload and find it
saved, click **Mark** (or **Mark all written answers**), poll the status, and see a result. Marking
is fake until Dec 3, but it runs through the same queue, worker and result routes the real marker
will use.

## Technical plan

- **No API contract change.** The routes and response models in `backend/openapi.json` stay as
  they are; only their behaviour becomes real. New error codes use the existing error shape.
- **No migration.** The existing `attempts`, `answers`, `point_verdicts` and `jobs` columns are
  enough.
- **MySQL runs at `READ COMMITTED`** (set in `core/db.make_engine`), so every statement sees the
  latest committed rows. A request that waits for a lock then reads what the winner committed,
  instead of an older snapshot taken while the user was being loaded.
- **Leases use the database clock** (`UTC_TIMESTAMP()` on MySQL, `datetime('now')` on SQLite), so
  workers in different containers agree on when a lease has run out.
- `papers/` (library, paper detail, page images) belongs to Amirul. Until his read side is real,
  tests use the IDs from the seeded database.

## Practice state

| Situation | Behaviour |
|---|---|
| `POST /attempts`, `start_fresh: false` | Returns the active attempt on the paper, or creates one (201). A published paper is required (404 otherwise) |
| `POST /attempts`, `start_fresh: true` | Closes the active attempt (`closed_at` set) and creates a new one in one transaction. A concurrent Start fresh that loses the one-active-attempt constraint gets 409 `attempt_conflict` |
| `PUT …/answers/{sid}`, no answer yet | Creates version 1 as a `draft` |
| latest version is `draft` | Updates its text |
| latest version is `queued` or `marking` | 409 `being_marked`; nothing changes |
| latest version is `marked` or `failed` | Creates version n + 1 as a `draft`; earlier versions and verdicts are kept |
| text is the same as the latest version | No change, no new version (a reload never creates an empty rewrite) |
| attempt is closed | Saving and marking return 409 `attempt_closed`; reading still works |

**Ownership.** Every route loads the attempt through `practice/repository.owned_attempt`, which
returns it only if `student_id` is the caller (404 otherwise), and the sub-question through
`sub_question_in_paper`, which returns it only if it belongs to the attempt's paper (404
otherwise). A result is readable by the answer's student, or by a teacher when one of the
answer's verdicts has a review request.

**Serialising writes.** Save, Mark and Mark all written first lock the attempt row
(`SELECT … FOR UPDATE`). Two requests on the same attempt therefore run one after the other, and
with `READ COMMITTED` the second sees the first's committed answer and job. This covers the race
between autosave and Mark: either the save lands first (and Mark queues the new text) or Mark lands
first (and the save gets 409 `being_marked`).

## Marking requests

One service function, `practice/service._queue_marking(db, attempt, sub_question)`, serves both
buttons:

1. Not a `text` sub-question → 422 `not_markable`.
2. No answer, or a blank one → 422 `empty_answer`.
3. Latest version `marked` → 409 `already_marked`.
4. Latest version `queued` or `marking` → the existing open `mark_answer` job for that answer is
   returned (202, same `job_id`); no new job. If no open job is found, the worker finished
   between the two reads: the answer is re-read and steps 3 and 5 apply to its current state.
5. Latest version `draft` or `failed` → the answer becomes `queued` and a `mark_answer` job
   (`payload {"answer_id": …}`, priority 10) is inserted **in the same transaction**.

`MarkQueued.marking_status` is always `"queued"` (the contract allows only that value); the status
poll shows `marking` once a worker has it.

**Mark all written answers** runs step 1–5 for the latest version of every text sub-question with
a non-blank answer, skipping (not failing on) blank, non-text, `marked`, `queued` and `marking`
answers. It runs in one transaction and returns only the jobs it created.

## Queue and worker (`jobs/queue.py`, `jobs/worker.py`, `jobs/handlers.py`)

- `enqueue(db, type, payload, priority)`: adds a job to the caller's transaction.
- `claim(db, worker_id, leases)`: `SELECT … WHERE status='queued' AND type IN (…) ORDER BY
  priority DESC, created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED`, then sets `status='running'`,
  `attempts += 1`, `locked_until = now + lease` and `locked_by` = a **new token per claim**
  (`<worker_id>:<random>`). Commits. `leases` maps each job type the worker runs to its lease in
  seconds (`mark_answer`: 120 s; the slowest real marking is two 30 s calls).
- `finish(db, claim)`: `UPDATE jobs SET status='done' … WHERE id=? AND locked_by=<token> AND
  status='running' AND locked_until > <database now>`. Returns whether a row changed. It runs **first** in the transaction that writes
  the result, so the result and the job's completion commit together; if it returns false the
  worker rolls back and the late result is discarded.
- `fail(db, claim, error, on_failed)`: under the same token and lease check, returns the job to `queued`, or
  sets it `failed` once `attempts >= max_attempts` (3) and calls `on_failed` in the same
  transaction.
- `reclaim_expired(db, types, on_failed)`: running jobs with `locked_until < now` (`FOR UPDATE
  SKIP LOCKED`) return to `queued`, or become `failed` (and `on_failed` runs) when they have used
  every attempt.
- **Handlers** (`jobs/handlers.py`): each job type has `run(db, payload) -> apply`, `on_failed(db,
  payload)` and a lease. `run` does the slow work without writing; `apply(db)` holds the writes.
  The worker calls `finish`, then `apply`, then commits; any exception goes to `fail`.
- `worker.run_once(session_factory, worker_id, handlers)`: reclaim, claim one job, run it. The
  loop calls it about every second while idle.
- Only `mark_answer` is wired. `extract_paper` needs a heartbeat (it runs longer than a lease and
  saves progress as it goes) and is added later.

`error` holds only the exception class name, `GiveUp: <code>`, or "lease expired …": an exception's message can
quote the student's answer, so it is never stored.

## Fake marking (the interface for Reece)

```
marking/service.py
mark_sub_question(db, sub_question_id, answer_text, *, model=None) -> MarkingResult
MarkingResult(marks_awarded, model, prompt_version, points: list[PointMark])
PointMark(code, verdict, issue, quote, quote_found, intended_term, awarded, note, reason)
```

The fake is deterministic: a scheme point is a `hit` (issue `none`) when a word of 5 or more
letters from its text or alternatives appears in the answer (case ignored); that word is the quote.
Otherwise it is a `miss` (issue `absent`, no quote). Awarded points are counted by
`marking/rules.count_marks`: capped at `rule_n` for "any n" and at the sub-question's marks.
`model = "fake"`, `prompt_version = "fake-0"`. The evaluation runner resolves a stable ref
(`demo26-1b`) to its `sub_question_id` before calling.

The `mark_answer` handler: loads the answer; stops if it is no longer `queued` or `marking`; sets
it `marking`; calls `mark_sub_question`; `apply` replaces the answer version's verdicts, sets
`marks_awarded`, `marking_status='marked'` and `marked_at`. `on_failed` sets the answer `failed`
if it is still `queued` or `marking`, so the status poll stops.

## Status and results

- `GET /attempts/{id}/status`: every sub-question of the paper in order, with its latest version
  (or nulls if never answered); `failure_message` for `failed` is "Marking is unavailable right
  now. Your answer is saved; try again in a few minutes."; `still_marking` is true while any latest
  version is `queued` or `marking`.
- `GET /answers/{id}/result`: the verdicts in point order. `expected` is the point's text for hit
  and close, `null` for a miss; `hint` is the point's hint for a miss. `counted` is `awarded`, or
  a teacher award on review. `textbook_pages` is empty until `scheme_point_pages` exist (Dec 4).
- The scheme-point and explanation routes stay stubs (Dec 3).

## Tests

Seams: the practice HTTP routes (`TestClient`, demo seed, stub sign-in), `jobs/queue.py`,
`worker.run_once` with an injected marker, and `mark_sub_question`.

- SQLite: Continue and Start fresh; autosave (draft, 409 while marking, new version after marking,
  unchanged text); another student's attempt and another paper's sub-question → 404; Mark twice →
  one job, same `job_id`; Mark all written skips blank, non-text and marked answers; worker marks
  an answer and the result shows; an injected failure retries and then ends `failed`; an expired
  claim can't commit a late result; expiry on the final attempt marks the answer `failed`.
- MySQL (`@pytest.mark.mysql`, `TEST_MYSQL_URL`): two workers claiming at once never get the same
  job; an expired claim can't finish or fail, before or after a second worker reclaims it; two concurrent Mark requests
  create one job and both return its ID; autosave racing Mark ends in one of the two valid orders.
- Smoke (`tests/test_smoke_practice.py`): demo seed → sign in → start → save → reload → Mark →
  worker → poll → result → Mark all written.
- Running the MySQL tests locally (CI needs a MySQL service for them): start a throwaway MySQL,
  then put its URL in `backend/.env.test` (gitignored; the tests read it) rather than in the
  command, because the session log records commands in `ai_log/`:

  ```
  docker run -d --name spmflow-test-mysql -p 127.0.0.1:3307:3306 -e MYSQL_DATABASE=spm_test \
    -e MYSQL_USER=spm -e MYSQL_PASSWORD=<pick one> -e MYSQL_ROOT_PASSWORD=<pick another> mysql:8.4
  # backend/.env.test:
  TEST_MYSQL_URL=mysql+pymysql://spm:<password>@127.0.0.1:3307/spm_test?charset=utf8mb4
  ```

  Then `pytest` runs the MySQL tests too. The tests create and drop their tables, so the database
  must be empty and used only by tests.

## Alternatives

- **Conditional updates on `marking_status` instead of locking the attempt.** Correct for a single
  answer, but Mark could still queue an older failed version while a save is creating version
  n + 1, and the fix (a "no newer version" check) needs a self-referencing subquery that MySQL
  refuses in `UPDATE`. Locking one attempt row is simpler and the contention is one student.
- **An `answer_id` column on `jobs`.** Faster duplicate lookup, but needs a migration; the open
  job is found through `payload` instead, which is fine at this size.
- **A trigger word that makes the fake fail.** Rejected: failures are injected in tests only.
