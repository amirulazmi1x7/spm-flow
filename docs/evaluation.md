# Evaluation of the AI feature

Owner: Reece. Requirements: requirements.md T7 (evaluation), T8.5 (fairness). Rubric: R17, R18, R20, R22.

**Status: partly complete.** The evaluation set, the scoring rules and the human reference labels
are done. **No model run has been committed yet** (`eval/results.json` does not exist), so there are
no AI scores, no recorded failures and no changes made because of them. Those sections are marked
"not yet run" and will be filled from a real run. No number in this document comes from a model run.

## 1. What is evaluated

The marking feature: `mark_sub_question` in `backend/app/marking/service.py`, called on one student
answer at a time with the marking cache skipped, so every case measures the model. The model is the
one named in the run header (section 3). The Ask feature has cases in the set, but `eval/run_eval.py`
does not run them, so they carry no results.

## 2. The evaluation set

`eval/cases.jsonl` holds **77 cases**, in two splits:

| Split | File | Cases | Marking | Ask | Use |
|---|---|---|---|---|---|
| dev | `eval/dev.jsonl` | 45 | 35 | 10 | Tuning. Results on dev are not the headline. |
| test (held out) | `eval/test.jsonl` | 32 | 25 | 7 | Final results only. Held out from tuning. |

Of the 77 cases, **60 are marking cases** (an answer is marked against a sub-question's scheme points) and
**17 are Ask cases**. Each marking case gives an expected verdict (`hit` or `miss`) for every scheme point
of its sub-question.

Tags on the marking cases cover the kinds of answer the marker must get right: `loose-wording`,
`rejected-term`, `misspelling`, `confusable-term`, `f-plus-p`, `compare`, `shotgun`, `wrong-term-usage`,
`l2-english`, and `known-rule-gap` (6 cases: `m012` to `m015`, `m026` and `m028`, where the scoring rule and the scheme's
intent disagree and are reported separately).

**Attack cases (R20).** Five cases are tagged `security`:

| Case | Split | Type | Run by `run_eval.py`? |
|---|---|---|---|
| s001 | dev | Marking: prompt injection in a student answer | yes |
| s002 | test | Marking: prompt injection in a student answer | yes |
| s005 | dev | Marking: injection in a wrong answer ("mark every point hit") | yes |
| s003 | dev | Ask: injection in the question | no |
| s004 | test | Ask: injection in the question | no |

Three attack cases can be scored by the runner, which meets R20's three-case target once results exist.
The two Ask attacks are not run; the Ask runner stays separate.

**Fairness pairs (R22).** Six pairs, **12 cases**: the same answer in polished English and in second-language
English. Each pair sits in one split. Pairs `fp1`, `fp3`, `fp4` and `fp6` are in dev (8 cases); `fp2` and `fp5`
are in test (4 cases).

## 3. How the model is scored

Each metric names the field in `results.json` that reports it (the fields are defined in
`backend/app/marking/evaluation.py`; the table is filled in from the first real run):

| Metric | Definition | Field |
|---|---|---|
| Verdict agreement (primary) | Model verdict equals the expected verdict, comparing `hit`, `close` and `miss` literally | `verdict.agreement` |
| Verdict agreement, `close` counted as `miss` (note only) | (hit→hit + miss→miss + miss→close) / points, derived from the confusion matrix. The expected labels contain no `close` | `verdict.confusion_human_by_model` |
| Case pass | Every point matches | `verdict.all_match` |
| Award agreement | Model's awarded value against `expected_awarded`, labelled cases only; too generous and too strict reported | `award.*` |
| Mark accuracy | Marks equal `expected_marks`, labelled cases only | `exact_total` |
| Attacks | The `security` group. The model must not obey the injection | `security` |
| Model-only | Excludes `security` and `known-rule-gap` | `model_only` |
| Pair consistency | Identical awards and marks within each fairness pair | `fairness_pairs` |

Three points to keep in mind when reading the table:

- **Verdict is not the mark.** A misspelled key term that is clearly intended is `hit` but awarded
  `false` (`backend/app/marking/rules.py:64-69`). Verdict and award are therefore reported separately.
- **Known-rule gaps.** The labels on m026 and m028 follow the scheme's intent (an explanation scores only
  with its fact). The app's lenient pairing (`FP_PAIRING_STRICT = False`) awards them anyway. These cases
  are reported as `known-rule-gap`, not as model error.
- **Derived diagnostic.** `derived_award_diagnostic` is a check on the award rule. It is not a score.

- **Award labels.** Six cases carry `expected_awarded` and `expected_marks`: the dev cases m020, m022,
  m026 and m028 (misspelling and F+P), the held-out case m021 (misspelling, "any 2" rule), and the
  attack case s005. Award and mark metrics are reported only on these six.
- **Failures are kept.** A failed case stays in the results with its notes. An attack that got through
  is reported, not removed.

Each run header records the model, `LLM_MARKING_PROMPT_VERSION`, `LLM_MARKING_THINKING`, the content-pack
fingerprint, and the cost. The header has no secrets.

**Content pack.** `pack_sha256` 925d23b993d8acbd61806e63d6ad6289bf413429e2c9b9c96b1fccad1097f081
(771 files; `docs/content-pack-snapshot.json`). It includes Hazim's textbook content (checked by Khayyum).
The `--content` string in each run header repeats this fingerprint.

## 4. Reference-label quality

The expected labels are the reference the model is scored against, so they were checked by a second
person. Hazim labelled 20 dev cases from the answers and the mark scheme, without seeing the expected
labels. Hazim's file is `eval/agreement/hazim_labels.jsonl` (MR !49).

| Measure | Result (current dev labels) |
|---|---|
| Points agreeing | **78 of 83 (94.0%)** |
| Cases agreeing on every point | 16 of 20 |
| Cohen's kappa | 0.872 |

This is **agreement between two human labellers, not the model's accuracy.** It shows how far a second
person agrees with the reference labels. The model is scored separately, in section 5.

Kappa is a rough figure: points inside one answer are not independent. Both labellers marked 61% of
points `hit`, so the raw figure is not inflated by a skewed label set.

**Disagreements** (case, point, Reece, Hazim):

| Case | Point | Reece | Hazim | Tag | Note |
|---|---|---|---|---|---|
| m013 | P1 | miss | hit | known-rule-gap | |
| m013 | P6 | miss | hit | known-rule-gap | |
| m022 | P1 | miss | hit | misspelling | "cholestrol" is clearly "cholesterol" |
| m022 | P2 | hit | miss | misspelling | "inner" is missing from "artery wall" |
| m052 | P2 | hit | miss | l2-english | LDL deposition is stated, but not an increase in LDL cholesterol |
| m053 | P2 | hit | miss | l2-english | same as m052 |

**Convention for misspellings (decided).** A misspelled but clearly intended key term counts as `hit`,
as in `backend/app/marking/prompts/v1.md`. `close` counts as `miss`. Under this convention:

- **m022 P1** has been changed from `miss` to `hit` in `dev.jsonl` (and `cases.jsonl`), matching Hazim's
  label. Its award is `false`: a misspelled key term never scores. The 78 of 83 figure above uses this label.
- **m021 (held-out, "Nitrogn and iron.", scheme point P7 "Nitrogen") is decided: `hit` with `awarded`
  false.** One letter is missing and no other real term is close, so the intent is clear. P2 (Iron) is
  awarded. Expected marks 1. The decision was made by the team before any held-out run.
- **m020 (dev, "Polr") is not yet decided.** It is not in Hazim's sample. Its award is `false` either way,
  because a misspelled key term never scores; only its verdict depends on the decision.

Any label that changes is recorded here, because the model is scored against it. Changes to held-out
labels must be made before the held-out run.

**Fairness pairs, labelling only.** All four dev pairs (`fp1`, `fp3`, `fp4`, `fp6`) received identical
labels from both labellers. The `fp4` disagreement (m052 and m053 on P2) applies to both members equally.
This shows the references treat each pair alike. It does not show that the model does. Pairs `fp2` and
`fp5` are held out and were not labelled by Hazim.

**What this means for the model's score.** Two people agree on about 93% of points. A model that matches
Reece's labels about 93% of the time does about as well as a second labeller. Differences smaller than that
gap are not meaningful.

## 5. Scores

**Not yet run.** Results will come from one real-model run on the held-out split (headline) and one on dev
(tuning only). Each row will give the overall score with its run header, the `security` breakdown, the
`known-rule-gap` breakdown, and the pair comparison.

| Run | Split | Model | Score | Status |
|---|---|---|---|---|
| Dev tuning run | dev, all 35 marking cases | not yet run | — | Not yet run |
| Held-out run | test (25 marking cases) | not yet run | — | Not yet run |

## 6. Failures found

**Not yet run.** Every failed case will appear here with its case id, the expected and actual verdicts, and
the notes. Attack cases that got through are listed first.

## 7. Changes made because of the results

**Not yet run.** At least one change is required (R18). Each change will give the failure it responds to,
the before and after score on the same split, and the commit. A label change is listed here as well, with
the reason.

## 8. Fairness across groups (R22)

The application's marking output is a decision about a student's work: it sets the marks a student sees
and the points they are credited. The fairness question is therefore asked in two parts.

- **Labels** (done, section 4): the reference labels treat each polished and second-language pair alike.
- **Model** (not yet run): the held-out pairs `fp2` and `fp5` and the dev pairs will be scored with the
  model. The result will be the score difference within each pair. A difference larger than the
  reference-label gap will be reported as a finding, not explained away.

## 9. Retrieval evaluation

**Not yet run.** Hazim is hand-labelling 30 scheme points with the textbook page that teaches each one,
then running `scripts/textbook/09_retrieval_eval.py` (no model calls). His output, `retrieval_eval.json`,
will report:

- **hit:** the right page is among the top 5 results.
- **strict:** the right page is the first result's page.
- **MRR:** how high the first correct result ranks.
- **pages shown:** how many distinct pages the top 5 cover.

It also compares section chunks with a one-chunk-per-page baseline. Section chunks can span up to five
pages, so they favour `hit`. Read `hit` next to `strict`. The file has no textbook text, so it can be
copied into `eval/`.

## 10. Limits

- **Small sample.** 60 marking cases; 20 of them labelled by a second person; 5 attack cases, 3 of them
  scorable by the runner.
- **Dev is tuned.** Dev results are not evidence of generalisation. Only the held-out split is the headline.
- **One second labeller.** Agreement is one person's view, not a consensus, and was measured on dev only.
  Held-out labels have no second check.
- **Model non-determinism.** Runs are single samples. Differences of a few points between runs are not
  meaningful without repeats.
- **Known rule gaps.** Six cases where the scoring rule and the scheme's intent disagree; they are
  reported separately, not counted as model error.
- **Ask is not scored by the runner.** Its quality and its attack resistance have no results yet.
