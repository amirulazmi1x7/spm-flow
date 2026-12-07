# Second-labeller agreement (marking)

`hazim_labels.jsonl` holds a second, independent set of labels for 20 of the marking cases in
`eval/dev.jsonl`, for human-to-human agreement in `docs/evaluation.md` (schedule: "Hazim labels
about 20 of them independently, without AI drafts").

- **Cases:** m003 m004 m009 m013 m015 m016 m018 m022 m023 m025 m028 m044 m046 m047 m050 m051
  m052 m053 m056 m057, from `eval/dev.jsonl` at `9ca214e`. They were picked by paper, fairness
  pair and a fixed seed, without looking at labels, notes or tags.
- **Blind:** the labeller saw only each case's `sub_question_id` and `answer`, the question and
  the scheme points, never `eval/dev.jsonl`'s labels. Labelled by hand, no AI drafts.
- **Format:** one line per case, `{"id", "expected": {point id: "hit" | "miss"}, "notes"?}`.
  Every point of the sub-question is labelled. `notes` explains the doubtful calls.
- **Convention:** the definitions in `backend/app/marking/prompts/v1.md`, with *close* counted as
  `miss` (if unsure, `miss`). A misspelled but clearly intended key term is `hit`, with a note.
  A different real term is `miss`.
- **Not in `cases.jsonl`:** these labels do not replace the reference labels and are not read by
  `run_eval.py` or `validate_cases.py`.
