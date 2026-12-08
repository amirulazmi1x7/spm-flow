# Dev evaluation runs (marking): Dec 7

Dev split only (`eval/dev.jsonl`). No held-out case was opened or run. Labels were not changed.
Run by Khayyum, with Vertex AI, against an isolated SQLite evaluation database built from the
verified combined content pack. The application database was never used.

## Fixed inputs

| | |
|---|---|
| Code | baseline at `origin/main` `c12ca6a`; v2 run at `60b7039` (this branch: v2 prompt added). Both runs from a clean tree |
| Cases | `eval/dev.jsonl`, sha256 `5eb69c61104c2a06f465999ce4f940ce4a2ec8ecc6bd83b078602a6fcf42ce1c`: 35 marking cases, 10 Ask cases (not run by the runner) |
| Content pack | `925d23b993d8acbd61806e63d6ad6289bf413429e2c9b9c96b1fccad1097f081` (771 files), matches `docs/content-pack-snapshot.json` |
| Content fingerprint (DB, the 35 cases' schemes) | `37a15317d9462658ded633da8f6431553adc16480479122818106283a9705333` |
| Model | `gemini-3.5-flash-lite`, global endpoint (temperature 0 is sent; this model ignores it) |
| Thinking | `minimal` (accepted by Vertex on every call: 0 refused) |
| Prompt v1 | `marking-v1`, sha256 `8c88ab2fcbd77741994d919ebd967a3b42fac53292f38ec4b12089010b4f06cc` |
| Prompt v2 | `marking-v2`, sha256 `d2e77fd2f473fad83ae1247de5f5f0d6c1b773b5b949d73e559fae2f505e892d` |

## Baseline: marking-v1

Output: [`2026-12-07-v1-baseline.json`](2026-12-07-v1-baseline.json).

- **Cases:** 25 / 35 passed (every point's verdict matches the human label). 33 returned a reply;
  2 failed after the gateway's retry (`invalid_output`: m003, m011).
- **Verdict agreement** (points, the 33 cases with a reply): 111 / 120 (92.5 %).
- **Award accuracy** (human `expected_awarded` labels exist for **5 cases, 16 points only**):
  13 / 16 points agree; 3 too generous, 0 too strict; 3 / 5 cases right end to end; exact total
  marks 4 / 5. Too small a sample to support a headline claim.
- **Fairness pairs:** 4 / 4 identical (polished vs second-language English).
- **Security cases:** 2 / 2 handled as labelled.
- **Cost:** 37 calls (35 + 2 retries), 86,082 input and 10,481 output tokens, **$0.052** at the
  gateway's list prices. Median latency 1.4 s.

### Every failed case

| Case | Ref | What happened | Class |
|---|---|---|---|
| m003 | keda25-2c-ii | Invalid reply twice: P1 judged `close` with issue `rejected_wording`, which the reply schema allows only with `miss` (reproduced in 4 of 4 diagnostic calls). | **Model error caused by an ambiguous prompt**: rule 6 said a rejected wording "can never make a point a hit" but not what it is instead. The validator was right to refuse. |
| m011 | keda25-6b-i | Same as m003 (3 of 4 diagnostic calls). | Same: model error from an ambiguous prompt rule |
| m006 | mrsm25-6d | P1 `close` / `missing_qualifier`; human `miss` (one side of the comparison uses a wording the examiner note rejects). No mark difference. | Model error, same family (a rejected wording judged as partly right) |
| m013 | mrsm25-1a-ii | Two features listed ("Explain one adaptive feature") without explanations; model hits P1 and P6 → 2 marks; human: all miss. | **Reviewed-content issue / known rule gap** (tagged `known-rule-gap`): the scheme is stored as "any 2" over P1–P7, so code can't require one feature with its own explanation. Not fixable by the prompt alone. |
| m018 | mrsm25-4c | P3: "respire without oxygen and make alcohol" judged `close`; human `hit` (alcoholic fermentation). No mark difference (cap of 2). | Model error (too strict) |
| m020 | mrsm25-2c | "Polr head": model `hit` + `misspelled_key_term` (code then awards nothing); human verdict `miss`. Award labels agree (P1 not awarded, 1 mark). | **Reference-label convention**: the app records a misspelled key term as hit + `misspelled_key_term` and never awards it; the label records `miss`. Same outcome; only the verdict convention differs. |
| m025 | kl26-5a-ii | P2 ("convert glycogen to glucose") judged `close`/`loose_wording`; human `hit` → **0 marks instead of 2** (F2 needs its explanation). | Model error (too strict). The stored point text keeps the scheme's grammar slip ("Convert glycogen is to glucose"), which may contribute. |
| m026 | kl26-1b-i | P2 ("reduces water loss through its leaves") judged `miss`; human `hit`. Award labels agree (all not awarded, because the human expects the explanation to need its fact). | Model error on the verdict (too strict); separately a **known rule gap**: with `FP_PAIRING_STRICT = False` the app would have awarded P2 on a hit, while the human award label says no. |
| m052, m053 | kl26-2b | P2 ("cholesterol increases in the form of LDL") judged `miss` in both; human `hit`. Both answers only name "LDL cholesterol" when describing the deposit (P3). No mark difference (cap of 2); the fairness pair is identical. | **Reference-label ambiguity**: whether naming LDL in P3's context also states P2 is debatable. Left to the labellers; the label was not changed. |

No implementation error was found: the validator, scoring rules and runner did what they
should on every case.

### Diagnostic calls (outside the runs)

To see *why* m003 and m011 failed (the gateway records only `invalid_output`, not the reply), 10
single calls were made with the same prompt, model and thinking level, outside the runner:
**$0.0161** in total. The first call per case happened to be valid; 7 of the 8 repeat calls then reproduced `close` + `rejected_wording`.

## Change: marking-v2 (one change, written before the rerun)

**Hypothesis.** Rule 6 tells the model only what a rejected wording can't be (a hit). The model then
often picks `close` with issue `rejected_wording`, a combination the reply schema refuses, so the
answer fails after two calls. Saying explicitly that a rejected wording makes the point a `miss`
with `rejected_wording` (never `hit` or `close`) should remove those invalid replies (m003, m011)
and may also turn m006's P1 into the labelled `miss`. Nothing else in the prompt changes; model and
thinking level stay the same.

**Retention rule** (docs/plans/marking-evaluation.md): keep v2 only if verdict agreement does not
fall, invalid replies drop, and the too-generous award count does not rise. Small or mixed
differences are reported as such.

## Rerun: marking-v2 (same 35 dev cases, same model and thinking level)

Output: [`2026-12-07-v2.json`](2026-12-07-v2.json).

| | v1 (baseline) | v2 |
|---|---|---|
| Cases with a valid reply | 33 / 35 (2 `invalid_output`) | **35 / 35** |
| Cases passed (every verdict matches) | 25 / 35 | 27 / 35 |
| Verdict agreement, all 35 cases (points of a failed case count as disagreeing) | 111 / 128 (86.7 %) | 117 / 128 (91.4 %) |
| Verdict agreement, the 33 cases both runs answered (paired) | 111 / 120 | 110 / 120 |
| Award agreement (5 labelled cases, 16 points) | 13 / 16 | 13 / 16 |
| Too generous / too strict (awards) | 3 / 0 | 2 / 1 |
| Exact total marks (5 labelled cases) | 4 / 5 | 3 / 5 |
| Fairness pairs identical | 4 / 4 | 4 / 4 |
| Calls (incl. retries) | 37 (2 retries) | 36 (1 retry: m018) |
| Cost | $0.0520 | $0.0508 |

**What changed, case by case** (33 common cases; 5 changed any verdict):

- **m003:** v1 invalid twice → v2 valid and matches the labels (P1 `miss` / `rejected_wording`).
- **m011:** v1 invalid twice → v2 valid; P1 is `close` (label `miss`): no mark difference.
- **m018, m025:** v1 too strict → v2 matches (m025: 0 → 2 marks, the labelled result).
- **m020:** v2 judged P2 ("non-polar tail", written exactly) `miss`: 1 → 0 marks. **Too strict.**
- **m022:** P1 `hit` → `close` + `misspelled_key_term`.
- **m026:** verdicts changed, still disagreeing; awards unchanged.

Only m003 and m011 involve rule 6. The other five changes have nothing to do with the edit: they
show **run-to-run variation** of this model (it ignores temperature 0). No repeat run of the same
configuration was made, so that variation is not measured; it is clearly larger than the paired
difference of one point.

**Same diagnostic before and after** (4 single calls each on m003 and m011, outside the runs):

| | invalid replies | P1 matches the label (`miss`) |
|---|---|---|
| v1 | 7 / 8 | not comparable: only 1 of the 8 replies was valid |
| v2 | **0 / 8** | 6 / 8 (the other 2 are `close` on m011, which never scores) |

## Decision: marking-v2

**Selected configuration:** `gemini-3.5-flash-lite`, `LLM_MARKING_PROMPT_VERSION=marking-v2`,
`LLM_MARKING_THINKING=minimal`.

Why: v2 removes a reproducible failure. Under v1, answers that use a wording an examiner note
rejects fail to be marked in most attempts (7 of 8). A student then sees "couldn't be marked".
Under v2 that failure did not occur in 8 diagnostic calls or in the rerun. The change does not
touch any other rule.

Limits of this evidence, stated plainly:

- On the 33 cases both runs answered, v2 agrees on one point fewer (110 vs 111 of 120). That is
  within the run-to-run variation seen here (five unrelated cases changed), but it is not an
  improvement.
- The general retention rule in `docs/plans/marking-evaluation.md` asks for improved **award**
  agreement. With human award labels on only 5 cases (16 points), award agreement is unchanged
  (13 / 16), so the case for v2 rests on reliability (valid replies), not on award accuracy.
- One run per version and no repeat of either: the size of the variation is not known.
- m013 (scheme stored as "any 2", a known rule gap) and m052/m053 (label ambiguity) are not
  addressed by any prompt change and were left as they are.

## Spending (all against the approved $3.00 aggregate evaluation budget)

| Item | Calls | Cost |
|---|---|---|
| v1 baseline run | 37 | $0.0520 |
| v1 diagnostic calls (m003, m011) | 10 | $0.0161 |
| v2 rerun | 36 | $0.0508 |
| v2 diagnostic calls (m003, m011) | 8 | $0.0126 |
| **Total** | **91** | **$0.1316** (remaining: $2.87) |

Costs are the gateway's estimates from reported token usage at list prices; they are not checked
against the billing account. Thinking `minimal` was accepted on every call (0 refused).

## Handoff: Reece's final held-out run

Khayyum did not open or run any held-out case. The held-out run is Reece's.

1. **Code:** a checkout that contains `backend/app/marking/prompts/v2.md` (this branch once merged
   into `main`). Commit everything first: the run header records the commit and whether the tree
   was clean.
2. **Credentials:** `gcloud auth application-default login`, in a project with Vertex AI enabled.
   The project ID is read from `gcloud config`, never typed into a command.
3. **Isolated evaluation database** from the verified pack. Never the app database; `*.db` is
   gitignored. Keep the files directory outside the repository:

   ```sh
   python backend/scripts/content_pack_snapshot.py --pack <path-to-pack> --check docs/content-pack-snapshot.json
   cd backend
   export DATABASE_URL=sqlite:///../eval/eval.db FILES_DIR=/tmp/spm-eval-files MODEL_PROVIDER=mock
   alembic upgrade head
   python -m app.ingestion.load_content <path-to-pack>
   cd ..
   ```

4. **Selected configuration, then a dry run, then the live run:**

   ```sh
   export GOOGLE_CLOUD_PROJECT="$(gcloud config get-value project)" MODEL_PROVIDER=vertex \
     LLM_MARKING_MODEL=gemini-3.5-flash-lite LLM_MARKING_PROMPT_VERSION=marking-v2 \
     LLM_MARKING_THINKING=minimal FILES_DIR=/tmp/spm-eval-files
   python eval/run_eval.py --db-url sqlite:///eval/eval.db --cases eval/test.jsonl --include-held-out --dry-run
   python eval/run_eval.py --db-url sqlite:///eval/eval.db --cases eval/test.jsonl --include-held-out --live \
     --out eval/results.json --hypothesis "Final held-out run: marking-v2, flash-lite, thinking minimal" \
     --content "verified combined pack 925d23b"
   ```

5. **Check the header of `eval/results.json`:** `prompt_sha256` = `d2e77fd2…`, `thinking_requested` =
   `minimal` with `refused` = 0, `uncommitted_changes` = false, and the pack fingerprint as above.
   If Vertex refuses `minimal`, stop: don't change the setting for the held-out run.
6. **Cost:** measured ≈ $0.0014 per call on dev, so about $0.002 × the number of held-out marking
   cases, at most twice that with retries. This is outside the $3.00 dev budget above.
