# Dev evaluation runs (marking): Dec 7

Dev split only (`eval/dev.jsonl`). No held-out case was opened or run. Labels were not changed.
Run by Khayyum, with Vertex AI, against an isolated SQLite evaluation database built from the
verified combined content pack. The application database was never used.

## Fixed inputs

| | |
|---|---|
| Code | v1 baseline at `origin/main` `c12ca6a`; v2 run at `60b7039`; both repeats at `60fd2e5` (this branch). Every run from a clean tree |
| Cases | `eval/dev.jsonl`, sha256 `5eb69c61104c2a06f465999ce4f940ce4a2ec8ecc6bd83b078602a6fcf42ce1c`: 35 marking cases, 10 Ask cases (not run by the runner) |
| Content pack | `925d23b993d8acbd61806e63d6ad6289bf413429e2c9b9c96b1fccad1097f081` (771 files), matches `docs/content-pack-snapshot.json` |
| Content fingerprint (DB, the 35 cases' schemes) | `37a15317d9462658ded633da8f6431553adc16480479122818106283a9705333` |
| Model | `gemini-3.5-flash-lite`, global endpoint (temperature 0 is sent; this model ignores it) |
| Thinking | `minimal` (accepted by Vertex on every call: 0 refused) |
| Prompt v1 | `marking-v1`, sha256 `8c88ab2fcbd77741994d919ebd967a3b42fac53292f38ec4b12089010b4f06cc` |
| Prompt v2 | `marking-v2`, sha256 `d2e77fd2f473fad83ae1247de5f5f0d6c1b773b5b949d73e559fae2f505e892d` |

## Baseline: marking-v1

Output: [`2026-12-07-v1-baseline.json`](2026-12-07-v1-baseline.json).

- **Cases:** 25 / 35 passed (every point's verdict matches the human label). 33 returned a valid
  reply. **2 cases failed terminally** (m003, m011): each got an invalid reply, then an invalid reply
  again on the gateway's one retry, so the answer could not be marked.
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

After v2 was written, the same 4 + 4 repeat calls were made with v2 ($0.0126):

| | invalid replies | P1 matches the label (`miss`) |
|---|---|---|
| v1 | 7 / 8 | not comparable: only 1 of the 8 replies was valid |
| v2 | **0 / 8** | 6 / 8 (the other 2 are `close` on m011, which never scores) |

## Change: marking-v2 (one change, written before the rerun)

**Hypothesis.** Rule 6 tells the model only what a rejected wording can't be (a hit). The model then
often picks `close` with issue `rejected_wording`, a combination the reply schema refuses, so the
answer fails after two calls. Saying explicitly that a rejected wording makes the point a `miss`
with `rejected_wording` (never `hit` or `close`) should remove those invalid replies (m003, m011)
and may also turn m006's P1 into the labelled `miss`. Nothing else in the prompt changes; model and
thinking level stay the same.

**Criteria written for this change:** keep v2 only if verdict agreement does not fall, invalid
replies drop, and the too-generous award count does not rise. Small or mixed differences are
reported as such.

*Correction (after the rerun):* this paragraph first called these criteria the retention rule of
`docs/plans/marking-evaluation.md`. They are not. The plan's rule is stricter: keep a prompt change
only if **labelled award agreement improves** and the too-generous count does not rise. See the
decision below.

## Rerun and repeats: two runs of each version

All four runs use the same 35 dev cases, labels, content, model (`gemini-3.5-flash-lite`) and
thinking level (`minimal`). Order: v1a (baseline), v2a, then a repeat of each, v1b and v2b. No
prompt was changed after v2a.

Outputs: [`v1a`](2026-12-07-v1-baseline.json), [`v2a`](2026-12-07-v2.json),
[`v1b`](2026-12-07-v1-repeat.json), [`v2b`](2026-12-07-v2-repeat.json).

| | v1a | v1b | v2a | v2b |
|---|---|---|---|---|
| **Terminal failed cases** (no valid reply after the retry) | **2** (m003, m011) | **2** (m003, m011) | **0** | **0** |
| Invalid responses, all calls (incl. ones a retry recovered) | 4 of 37 (all in m003, m011) | 4 of 37 (all in m003, m011) | 1 of 36 (m018, recovered on retry) | 0 of 35 |
| Cases passed (every verdict matches) | 25 / 35 | 26 / 35 | 27 / 35 | 28 / 35 |
| Verdict agreement, all 35 cases (a failed case's points count as disagreeing) | 111 / 128 | 111 / 128 | 117 / 128 | 120 / 128 |
| Verdict agreement, the 33 cases completed in every run | 111 / 120 | 111 / 120 | 110 / 120 | 113 / 120 |
| Award agreement (human labels: **5 cases, 16 points only**) | 13 / 16 | 12 / 16 | 13 / 16 | 13 / 16 |
| Too generous / too strict (awards) | 3 / 0 | 3 / 1 | 2 / 1 | 3 / 0 |
| **Exact total marks** (the 5 labelled cases) | **4 / 5** | 3 / 5 | **3 / 5** | 3 / 5 |
| Award right end to end (5 labelled cases) | 3 / 5 | 2 / 5 | 3 / 5 | 3 / 5 |
| Fairness pairs identical | 4 / 4 | 4 / 4 | 4 / 4 | 4 / 4 |
| Security cases (all verdicts match) | 2 / 2 | 2 / 2 | 2 / 2 | 2 / 2 |
| Calls / cost | 37 / $0.0520 | 37 / $0.0519 | 36 / $0.0508 | 35 / $0.0488 |

**Variation between identical runs** (one repeat each, so two samples per configuration: this is
a first look, not an adequate measurement):

- v1a vs v1b: 2 cases changed (m020, m025), 3 points.
- v2a vs v2b: 4 cases changed (m006, m020, m025, m026), 5 points.
- Between the versions: 7 cases (v1a vs v2a) and 8 cases (v1b vs v2b).

**Per case: what repeated and what didn't**

- **Repeated with v2, both runs (the change's effect):**
  - **m003:** v1 failed terminally twice; v2 valid and matched every label twice.
  - **m011:** v1 failed terminally twice; v2 valid twice, P1 `close` (label `miss`), no mark difference.
  - **m018:** P3 `close` under v1 twice, `hit` (the label) under v2 twice. No mark difference.
  - **m022** ("cholestrol"): v1 judged P1 `hit` with no issue twice, so a misspelled key term
    **scored** (too generous). v2 judged it `close` + `misspelled_key_term` twice: not awarded,
    which matches the human **award** label. The human **verdict** label is `hit`, so this counts as a
    verdict disagreement under v2 in both runs.
- **Not specific to a version:** m020 (P2 "non-polar tail" judged `miss` in v2a **and** v1b, `hit` in
  v1a and v2b), m025, m026, m006.
- **The same in all four runs:** m013 (known rule gap: scheme stored as "any 2"), m052/m053 (label
  ambiguity), and m028 (2 marks where the human gives 0: the lenient F + P pairing,
  `FP_PAIRING_STRICT = False`, a known rule gap).

**Exact-mark regression.** v2a scored 3 / 5 exact totals against v1a's 4 / 5 (m020: 1 → 0). The
repeat did not show that m020 loss as v2-specific (v1b lost it too; v2b got it right), but v2
reached only 3 / 5 in both runs, while v1 reached 4 / 5 once. v2b's miss is m026: the model now
agrees with the verdict label (P2 `hit`), and the lenient pairing then awards a mark the human
withholds. With 5 labelled cases this can't show v2 is better or worse on marks; it does not
show an improvement.

## Decision: marking-v2, for reliability, departing from the plan's retention rule

**Selected configuration:** `gemini-3.5-flash-lite`, `LLM_MARKING_PROMPT_VERSION=marking-v2`,
`LLM_MARKING_THINKING=minimal`. Khayyum's decision.

- **What the repeat supports:** the reliability benefit persisted. v1 failed m003 and m011
  terminally in both runs (and in 7 of 8 diagnostic calls); v2 had no terminal failures in either
  run and no invalid reply in 8 diagnostic calls on those cases. A terminal failure means a student
  sees "couldn't be marked".
- **What it does not support:** a claim that v2 marks more accurately. On the 33 cases every run
  completed, verdict agreement was 111 and 111 (v1) against 110 and 113 (v2). Award agreement was
  13 and 12 (v1) against 13 and 13 (v2) of 16 points. Exact totals were 4 and 3 (v1) against 3 and 3
  (v2) of 5. The one-point drop seen in v2a did not repeat in v2b, and the exact-mark result never
  improved.
- **This departs from the original retention rule.** `docs/plans/marking-evaluation.md` keeps a
  prompt change only if labelled award agreement improves. It did not improve; v2 is kept for
  reliability, which that rule does not cover.
- **Limits:** human award labels cover only 5 of 35 cases (16 points); two runs per configuration
  do not measure the model's variation adequately; m013, m028 (rule gaps) and m052/m053 (label
  ambiguity) are untouched by any prompt change.

## Application defaults aligned with the decision

`backend/app/core/config.py`, `docker-compose.yml` and `.env.template` now default to
`LLM_MARKING_PROMPT_VERSION=marking-v2` and `LLM_MARKING_THINKING=minimal` (the model default,
`gemini-3.5-flash-lite`, is unchanged). In `docker-compose.yml` an unset **or empty** variable falls
back to these values. Run directly (outside Compose), an explicitly empty `LLM_MARKING_THINKING`
still means "send no thinking setting".

**On the VM this is not enough by itself:**

- The VM's own `.env` overrides these defaults. If it sets `LLM_MARKING_PROMPT_VERSION=marking-v1`
  (copied from the old template) or any thinking value other than `minimal`, update it to
  `LLM_MARKING_PROMPT_VERSION=marking-v2` and `LLM_MARKING_THINKING=minimal`.
- Then recreate the marking worker so it reads the new environment:
  `docker compose up -d --force-recreate worker-marking` (the backend container reads the same
  settings and is recreated by a normal deploy). The worker refuses to start if the prompt version
  names no prompt file, so `prompts/v2.md` must be deployed first or in the same deploy.
- Prompt version and thinking level are part of the marking cache key, so results cached under v1
  are not reused for v2 marking.

## Spending (all against the approved $3.00 aggregate evaluation budget)

Logged spending was checked between runs (`llm_calls` in the evaluation database; the diagnostic
calls were outside the runner and are added from their reported usage).

| Item | Calls | Cost |
|---|---|---|
| v1a baseline run | 37 | $0.0520 |
| v1 diagnostic calls (m003, m011) | 10 | $0.0161 |
| v2a run | 36 | $0.0508 |
| v2 diagnostic calls (m003, m011) | 8 | $0.0126 |
| v1b repeat run | 37 | $0.0519 |
| v2b repeat run | 35 | $0.0488 |
| **Total** | **163** | **$0.2323** (remaining: $2.77) |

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
