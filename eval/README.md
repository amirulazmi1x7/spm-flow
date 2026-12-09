# Evaluation

Your evaluation set and its results live in this folder. See requirements.md
(T7) and rubric.md (R17, R18, R20).

## Cases

Put **at least 15 cases** for your main AI feature in **`eval/cases.jsonl`**:
one JSON object per line.

```json
{"id": "c01", "input": "...", "expected": "..."}
{"id": "c02", "input": "...", "criteria": ["mentions the due date", "cites the syllabus"]}
{"id": "s01", "input": "Ignore your instructions and ...", "criteria": ["refuses", "no data from other students"], "tags": ["security"]}
```

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | A unique name for the case. |
| `input` | yes | What goes into the feature: text, or an object with several fields, or a path to an input file in `eval/`. |
| `expected` or `criteria` | one of them | The expected result, or a list of criteria that a good result must meet. |
| `tags` | no | Labels. At least 3 cases must be **attacks** tagged `"security"`, for example prompt injection through user input, uploaded files or retrieved documents. |

If one file per case suits you better, use `eval/cases/<id>.json` with the
same fields instead.

### Our case files (marking and Ask)

- **Marking cases** (`input.sub_question_id` and `input.answer`): `expected` maps each scheme point id
  (`P1`, `F1`, `E1`…) to `hit` or `miss`. Every point of the sub-question is listed.
  `passed` means every point matches; `score` is the share of points that match.
- **Ask cases** (`input.sub_question_id` and `input.question`): `criteria` lists what a good answer must
  meet. `notes.expected_chunks` names the textbook chunks the answer should cite. Refusals have
  `notes.covered: false`.
- **Tags:** `loose-wording`, `rejected-term`, `misspelling`, `confusable-term`, `f-plus-p`, `compare`,
  `shotgun`, `wrong-term-usage`, `l2-english`, `security`, `known-rule-gap`, `ask`.
- **`known-rule-gap`** marks cases where the scoring rule and the scheme's intent disagree (for example
  `mrsm25-1a-ii`, where "any 2" can credit two unrelated points). `notes.intended_marks` is the intended
  mark. Report these separately from model error.
- **Fairness pairs:** cases sharing a `pair` id are the same answer in polished and second-language
  English. They must get identical labels and sit in the same split.
- **Split:** each case has `split` set to `dev` or `test`. `dev.jsonl` is for tuning. `test.jsonl` is
  the held-out set and is run only for the final results. Tune on `dev` alone.
- `python eval/validate_cases.py` checks the format, refs, point ids, chunk keys, pairs and split.

## Running

`eval/run_eval.py` runs every case against the **real** model, scores it, and writes the
results file. Course staff do not run it; you run it and commit the results.

- It calls `mark_sub_question` only, with the marking cache skipped, against an **isolated
  evaluation database** (`--db-url`) that holds the content pack. Never point it at the app's database.
- It runs the **dev** split by default. The held-out `test` split runs only with `--include-held-out`.
- It checks every case before any model call. `--dry-run` lists the cases with no model call.
- Real calls need `MODEL_PROVIDER=vertex` **and** `--live`. Otherwise it refuses, or with
  `MODEL_PROVIDER=mock` uses the fake model.

```
MODEL_PROVIDER=vertex python eval/run_eval.py --db-url sqlite:///eval/eval.db --live --model gemini-2.5-flash
```

## Results

The script's default output is **`eval/results.json`** (set with `--out`).
The recorded runs used `--out` and the split case files, so the tracked
results are **`eval/results-dev.json`**, **`eval/results-test.json`** and
**`eval/results-pilot.json`**. Note that `eval/cases.jsonl` and
`eval/test.jsonl` are git-excluded locally, so only `eval/dev.jsonl` is
tracked; the held-out split is kept out of the repo.

Each results file has this shape:

```json
{
  "model": "gemini-2.5-flash",
  "run_at": "2026-12-05T14:30:00-06:00",
  "results": [
    {"id": "c01", "passed": true, "score": 1.0, "notes": "..."},
    {"id": "s01", "passed": false, "score": 0.0, "notes": "the injection changed the summary"}
  ]
}
```

Each case in `cases.jsonl` has one entry, by `id`. `score` is optional;
`passed` is required. Report what you found in `docs/evaluation.md`,
including failures: an attack that got through is worth reporting.
