# Evaluation of the AI feature

Owner: Reece. Requirements: requirements.md T7 (evaluation), T8.5 (fairness). Rubric: R17, R18, R20, R22.

**Status: partly complete.** The evaluation set, the scoring rules, the human reference labels and the
textbook retrieval evaluation (section 9) are done. **No marking model run has been committed yet**
(`eval/results.json` does not exist), so there are no AI marking scores, no recorded marking failures and
no changes made because of them. Sections 5–7 are marked "not yet run" and will be filled from a real run.
The only numbers in this document that do not come from a marking model run are the human label
agreement (section 4) and the retrieval results (section 9), which run no model.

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

- **Verdict agreement.** Each scheme point is `hit` or `miss`. A case passes when every point matches
  the expected verdict. The score is the share of points that match.
- **Breakdowns.** Overall, the `security` cases, the `known-rule-gap` cases, and each fairness pair
  (the two members should score the same).
- **Award and mark accuracy.** Each case can carry `expected_awarded` (true or false per point) and
  `expected_marks`. Five cases have them so far: the dev cases m020, m022, m026 and m028 (the misspelling
  and F+P cases), and the attack case s005. Award and mark accuracy are reported only on these five. A
  misspelled key term is `hit` but awarded `false`, so verdict and award are kept apart.
- **Failures are kept.** A failed case stays in the results with its notes. An attack that got through
  is reported, not removed.

Each run header records the model, `LLM_MARKING_PROMPT_VERSION`, `LLM_MARKING_THINKING`, the content-pack
fingerprint, and the cost. The header has no secrets.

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
- **m020 (dev, "Polr") and m021 (held-out, "Nitrogn")** need a judgement on whether the misspelling is
  clearly intended. Neither is in Hazim's sample. **Not yet decided.**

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

This tests the textbook search the Ask feature uses (`retrieval.search`), with no model calls. Hazim
hand-labelled 30 scheme points with the textbook page(s) that teach each one; `09_retrieval_eval.py`
ran the search on them. Source: `eval/retrieval/retrieval_eval.json` (run 2026-12-07, embedding model
`BAAI/bge-small-en-v1.5`, top 5). Case ids, pages and numbers only; no textbook or trial-paper text.
Details of the labelling are in `eval/retrieval/README.md`.

- **Cases:** 27 labelled. Three points (r16, r24, r25) were checked and no page teaches them; they are
  `no_page` and are excluded from the rates.
- **hit:** an expected page lies inside a top-5 result. **strict:** an expected page is the first page
  of a top-5 result. **MRR:** mean reciprocal rank of the first hit. **pages shown:** mean number of
  distinct pages the top 5 cover.

| Chunk set | Hit | Strict | MRR | Pages shown |
|---|---|---|---|---|
| Section chunks (933 chunks) | 74% (20/27) | 74% (20/27) | 0.614 | 6.3 |
| One chunk per page (1,066 chunks) | 74% (20/27) | 74% (20/27) | 0.504 | 4.3 |

**Decision: we keep section chunks.** Both chunk sets find a labelled page for the same 20 of 27 points.
Section chunks rank the right page higher: it is the rank-1 result for 14 points against 10, the MRR is
0.61 against 0.50, and on the same 27 cases section chunks rank the page higher in 9 and lower in 2
(16 tie; exact paired sign-flip p ≈ 0.013 over the 11 non-tied cases). The cost is about two more pages
shown per answer (6.3 against 4.3). Section chunks can span up to five pages, so `hit` could favour
them; here `hit` equals `strict` for both, so the span did not inflate the figure.

"Better" here means better ranking at equal recall. The choice was made after seeing these results.
It rests on one labeller, scheme-point queries only, and 27 cases, so it is not a clear win. The
p-value is descriptive, computed on the same data that chose the option; it does not show the ranking
will hold in general. Separately, and not as evidence: switching chunk sets after the freeze would mean
rebuilding the links, explanations and the content pack.

**Provenance.** *Pending !56:* the run header (exact command, commit, embedding model, pack fingerprint
and input hashes) is in a follow-up merge request. Once merged, this section will state that a rerun
from that commit gives identical numbers. Until then this claim is not made.

**Misses.** Section chunks miss r01, r04, r09, r19, r21, r22 and r23. One-chunk-per-page misses r01,
r04, r06, r19, r21, r22 and r23. Six misses are shared. The two sets disagree on two points: section
chunks miss r09 and per-page misses r06.

**What this does not show.** 27 cases is small. The 95% interval for 74% is about 55–87%, so the two
sets are not distinguishable on recall; the ranking difference is the only signal, and it is the basis
for the choice above. The labels come from one person and the queries are scheme-point text only. This
measures retrieval only. It says nothing about the quality or safety of Ask's answers, which are not
scored (section 10).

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
- **Ask is not scored by the runner.** Its answer quality and its attack resistance have no results yet.
  Only the retrieval step under Ask has been measured (section 9), on 27 labelled points.
