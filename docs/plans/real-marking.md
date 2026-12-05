# Real marking (Gemini judges, code scores)

## Problem

Marking is fake: `marking/service.py` awards a point when a long word of it appears in the answer.
Dec 3 replaces the fake with the design in `docs/spec.md` ("AI pipeline") and
`docs/design-notes.md` §7. Gemini judges each scheme point of one sub-question; code validates the
reply, applies the scoring rules and saves the result through the existing Mark endpoint, queue
and worker (`docs/plans/practice-marking-flow.md`). The evaluation runner calls the same marker
directly.

## Technical plan

- **No API contract change, no migration.** `MarkingResult`, `PointMark`, the `mark_answer`
  handler's run → apply flow and `_store` stay as they are. The status and result routes are
  unchanged.
- **One call per sub-question** through `llm/gateway.py`, purpose `marking`, temperature 0. In
  mock mode (`MODEL_PROVIDER=mock`) the marker supplies a deterministic reply and everything else
  (validation, rules, storage) runs as with Vertex.
- **The model judges, code decides.** The model returns a verdict per point; code checks it,
  decides `awarded` and counts the marks.
- **Uncached.** `mark_sub_question` never caches. The marking cache (scheduled separately) goes in
  the worker path (the handler), so the evaluation runner, which calls `mark_sub_question`
  directly, always measures the model.

### Interface

```
marking/service.py
mark_sub_question(db, sub_question_id, answer_text, *, model=None, gateway=None,
                  mock_reply=None, user_id=None) -> MarkingResult
```

- `model`: overrides the configured marking model (Reece compares models with it).
- `gateway`: an `LlmGateway`; by default one bound to `db`'s engine, so the usage log lands in the
  same database.
- `mock_reply(context) -> dict | str`: the canned model reply in mock mode; tests pass invalid
  replies through it. Default: `default_mock_reply`.
- `user_id`: written to `llm_calls` only (for the daily limits); never sent to the model.
- Nothing may be pending in `db` during the call: the gateway logs each attempt in its own
  transaction.
- Raises `LlmError` when the gateway gives up (timeout, server error, invalid output twice).
- The evaluation runner resolves a stable ref (`demo26-1b`) to its `sub_question_id` before
  calling.

## Response schema and validation (`marking/schemas.py`)

`response_model(point_codes, answer)` builds a Pydantic model for one call:

```
{"points": [{"point_id": <one of the requested codes>,
             "verdict": "hit" | "close" | "miss",
             "issue": none | absent | loose_wording | missing_qualifier | wrong_term |
                      misspelled_key_term | incorrect | contradiction | rejected_wording,
             "quote": string | null,          (must be found in the answer)
             "intended_term": string | null,  (≤ 100, the column's size)
             "reason": string}]}              (the prompt asks for ≤ 25 words)
```

`point_id` is an enum of the requested codes, so Vertex's constrained decoding can only return
those. Free text (quote, reason) has no length check, so a wordy but correct reply never costs a
retry; the handler cuts `reason` (300) and `note` (255) to their columns when storing, because
MySQL refuses longer values and the paid-for result would be lost. A validator on the whole reply
then rejects:

| Check | Rejected |
|---|---|
| Point set | a requested point missing, or a point twice |
| `hit` | issue other than `none` / `misspelled_key_term` |
| `close` | issue other than `loose_wording` / `missing_qualifier` / `misspelled_key_term` |
| `miss` | issue other than `absent` / `wrong_term` / `incorrect` / `contradiction` / `rejected_wording` |
| Quote | `hit` or `close` without a quote; `miss` with one |
| Intended term | present without `misspelled_key_term`, or missing with it |
| Evidence | a `hit` / `close` quote that is not in the answer (below) |

**Quote check.** Exact, after limited normalisation: curly quotes, dashes and non-breaking spaces
become their plain forms and runs of whitespace become one space. **Case and symbols are kept**:
`TB` and `tb` are different genotypes, so a quote `TB` is not found in an answer that says `tb`.
The match must start and end on word boundaries (`TB` is not found inside `TTBb`). No fuzzy
matching. The returned quote is stored and shown as returned; it is never edited.

(Hazim's Ask check, `ask/checks.py` on `ask/endpoints`, also ignores case and markdown emphasis.
That suits textbook passages but not student answers, so marking keeps its own normaliser.)

### Retries

The validator runs inside the gateway's `model_validate_json`, so every failure above is
`invalid_output`, and the gateway's single immediate retry covers it, as it covers timeouts, 429
and 5xx. **A normal marking attempt makes at most two gateway calls.** When the gateway gives up
it raises `LlmError`; the handler turns it into `GiveUp`, and the worker fails the job at once
(`queue.fail(..., final=True)`), so the answer becomes `failed` and polling stops. Job retries
remain for crashes and expired leases: a worker that dies mid-call is reclaimed and the next
attempt makes up to two more calls. Any other exception (a database error while storing, a bug)
also re-runs the attempt. So two paid calls per Mark click is the normal case, not an absolute
limit (worst case `max_attempts` × 2 = 6). Both `finish` and the final `fail` keep the
lease-token and expiry check (`_still_mine`).

## Scoring rules (`marking/rules.py`, pure functions)

Applied in two passes, so strict pairing can't loop.

**Pass 1, each point on its own** (`judge_point`):

1. `misspelled_key_term`: if the quote contains a known confusable real term for the intended term
   (e.g. glycogen for glucagon, meiosis for mitosis; a short fixed list in `rules.py`), it becomes
   `miss` / `wrong_term`, not awarded, note "“glycogen” is a different term from “glucagon”."
   The quote is kept as the evidence for the reclassification (the only miss with a quote).
   Otherwise it stays as returned, not awarded, note "Right idea, but a key term is misspelled:
   write “glycolysis”. Misspelled key terms do not score."
2. `hit` with issue `none`: every reviewed mandatory term of the point must appear in the answer,
   unless the answer uses one of the point's listed alternatives (the terms belong to the main
   wording). Matching (`term_present`):
   - A printed slash between words is a choice: "hot/soapy water" is "hot water" or "soapy water"
     (Kedah 8(c)). A slash next to digits or symbols stays literal (`mg/dm3`).
   - Ordinary words match in any case, and the last word may take a plural `s`/`es`: `All` matches
     "all" (KL 5(b)(ii)); "lactic acid" matches "Lactic acids".
   - Scientific identifiers match exactly with no plural (`is_identifier`): a token with a digit
     or symbol (`O2`, `Na+`), a capital after its first letter (`ATP`, `TB`, `TtBb`), a genotype
     of same-letter pairs (`Tt`, `ttbb`), or a whole term of at most two letters (`tb`, `Fe`). So
     `tb` is not `TB`, `TB` is not `TBs`, `ATP` is not `atp`.
   - Whole words only ("acid" is not in "acidic").
   If a term is missing, the point becomes `close` / `loose_wording`, not awarded, note "This point
   needs the term “lactic acid”."; the quote is kept. Otherwise the point is correct. The check can
   only remove a mark the model gave, never add one.
3. Everything else is not correct.

**Pass 2, pairing** (`apply_pairing`), using only the stored `pair` links (an explanation's
`pair` names its fact's code; prefixes such as F/P/E are never read):

- An explanation (a point with `pair`): lenient (`FP_PAIRING_STRICT = False`) it is awarded when
  correct; if its fact is not correct it gets the note "In SPM, this explanation usually needs its
  matching fact (F1) to score." Strict: awarded only when it and its fact are correct; otherwise
  the note "This explanation scores only together with its matching fact (F1)."
- A fact (a point some explanation names): awarded only when it is correct **and** at least one
  of its explanations is awarded. A correct fact left without one gets the note "This point
  scores only together with its explanation."
- Any other point: awarded when correct.

Strict mode reads the fact's pass-1 correctness, and a fact reads its explanations' pass-2
awards, so there is no cycle.

**Marks:** `count_marks` (unchanged): one per awarded point, capped at n for "any n" and at the
sub-question's marks.

**Teacher awards (Hazim).** `reviews/service.recount_marks` counts a point once when the AI or a
teacher awarded it and calls `marking.rules.count_marks` (its private copy is deleted), so both
paths use the same cap. `point_verdicts` (the AI's verdict and award) is never changed by a
review. **Limitation:** pairing is not re-run after a teacher award. If a teacher awards P1, its
fact F1 (correct but not awarded because P1 was missed) does not start counting; the student can
request a review of F1 as well.

## Prompt v1 (`marking/prompts/v1.md`, `marking/build_prompt.py`)

`prompt_version = "marking-v1"`. The system instruction (`v1.md`) holds every rule: the examiner
role; no marks or totals; exact meanings of hit / close / miss and their issues; "if unsure
between hit and close, choose close"; `exact` schemes accept only the point's wording, its
alternatives and approved accepted wordings; `sample`, `any_relevant` and `f_plus_p` accept the
same meaning in other words, with textbook passages used only to judge whether other wording is
still correct biology, never to add points; mandatory terms and examiner notes are binding; a
rejected wording is never a hit; compare points need both sides; **the app's spelling policy**
(a misspelled key term never scores: judge it as if spelled correctly, set
`misspelled_key_term` and the intended term; a different real term is `wrong_term`; ordinary
spelling and grammar are ignored); quotes copied exactly, including case and symbols, for hit and
close only; and the untrusted-data notice.

The user message (`build_prompt(context)`):

```
<question> stem, sub-question label, prompt, marks, command word </question>
<diagram> admin-checked description </diagram>                       (if any)
<scheme kind="sample" rule="any 3" marks="3">
P1: text
  Alternatives: …   Mandatory terms: …   Explains: F1   (when present)
  Examiner note (accept|reject): …                      (every note for this point)
Examiner notes for the whole sub-question: …
</scheme>
<accepted_wordings> <wording point="P2">…</wording> … </accepted_wordings>   (approved only)
<textbook> <passage id="1" points="P1,P2">…</passage> … </textbook>        (not for exact)
<student_answer>…</student_answer>
Judge every scheme point: P1, P2, …
```

- Every examiner note is kept; there is no "spelling-only" filter.
- **Untrusted, wrapped** (`llm/text.wrap_untrusted`): the student answer, each accepted wording
  and each textbook passage. A closing tag of the same name inside the text, in any case and
  spacing, is defused. Instructions stay outside wrappers.
- **Length limits before wrapping:** answer 3000 characters (the API limit), accepted wordings
  500 each and 10 per point, passages 1500 each and 6000 in total, rank 1–2 per point, each chunk
  once.
- **Missing passages:** `<textbook>` says "No textbook passages are linked to these points;
  judge from the scheme." Marking works from the scheme alone.
- No student name, ID or school. Prompts, answers and raw replies are never logged; the gateway
  logs only codes.

## Mock mode

`default_mock_reply(context)`: a point is a `hit` (issue `none`) quoting the student's own word
when a word of 5+ letters from its text or alternatives appears in the answer (case ignored);
otherwise a `miss` (`absent`). The reply goes through the same validation and rules (so a mock
hit can still lose its mark to a missing mandatory term) and is stored with model `mock`.
Failures are injected only in tests (`mock_reply=` or `gateway=`).

## Tests

- `rules.py`: quote check (case, symbols, `TB`/`tb` regression, boundaries, spacing), misspelled
  key term, confusable → wrong term, mandatory term missing despite `hit`, mandatory-term
  matching (slash choices, ordinary words in any case, identifiers exact: `tb`/`TB`, `TB`/`TBs`,
  `All`/`all`), an alternative waiving the terms, lenient and strict pairing, a fact without an
  awarded explanation, `count_marks`.
- Storage: a note longer than its column is cut, not fatal (MySQL refuses it).
- `schemas.py` (raw JSON): valid; invalid JSON; missing, duplicate and unknown point; each
  inconsistent field combination; quote not in the answer.
- `build_prompt`: student text only inside its wrapper; a planted `</Student_Answer >` can't
  close it; limits before wrapping; every note kept; mandatory terms shown; no passages; nothing
  about the student.
- `mark_sub_question` (mock gateway, demo seed): scores and caps; a persistent invalid reply
  raises `LlmError` after exactly two `llm_calls` rows.
- Worker: a gateway failure fails the job and the answer after one attempt; a crash is still
  retried; the existing lease tests.
- Reviews: a teacher award recounts with the shared cap and keeps the AI verdict.
- Smoke: demo seed → save → Mark → worker → poll → result through the API.

## Alternatives

- **Points as an object keyed by code** (guarantees each point once). Rejected: the spec's
  list shape is what the frontend and evaluation already expect, and the validator rejects
  duplicates explicitly.
- **Quote check after the gateway with its own re-mark call.** Rejected: a second retry layer
  multiplies paid calls (up to 4 per attempt, 12 per click with job retries).
- **Fuzzy quote matching.** Rejected for v1: it could turn a changed genotype into evidence.
- **Lowering `max_attempts` for marking jobs instead of `GiveUp`.** Rejected: it also drops the
  retry after a worker crash.
- **Re-running pairing after a teacher award.** Rejected for now: it would make an F count that
  no one reviewed; see the limitation above.
