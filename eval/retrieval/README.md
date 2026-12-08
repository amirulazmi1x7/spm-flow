# Retrieval evaluation (textbook pages)

`retrieval_eval.json` holds the results of step 09 (`scripts/textbook/09_retrieval_eval.py`,
design-notes §6 "Retrieval evaluation"): for a scheme point whose textbook page is known, is that
page in the top 5 results of the app's `search()`? Section chunks (step 04's `chunks`, 933) are
compared with a one-chunk-per-page baseline (`chunks_per_page`, 1,066).

- **Cases:** 30 scheme points, 6 per paper, picked by `09_retrieval_eval.py --sheet 30 --seed 9`
  (ids `r01`–`r30` in that order). The query is the scheme point's text from
  `trials/scheme-points.csv`, read at run time.
- **Labels:** printed textbook page(s) that teach each point, found by hand in the Form 4 and
  Form 5 textbooks, no AI drafts and no search tool. Several pages mean any counts.
  `no_page` = checked, and no page teaches the point. 27 labelled, 3 `no_page`, 0 unlabelled.
- **Not in the repo:** the labelling sheet carries scheme-point text and stays under `content/`;
  textbook pages are copyrighted. This file holds ids, page numbers and results only.

## Results (top 5, 27 cases, `bge-small-en-v1.5`)

| Chunk set | Hit | Strict | MRR | Pages shown |
|---|---|---|---|---|
| Section chunks | 74% (20/27) | 74% | 0.614 | 6.3 |
| One chunk per page | 74% (20/27) | 74% | 0.504 | 4.3 |

- `hit`: an expected page lies inside a top-5 chunk's page span. `strict`: an expected page is a
  top-5 chunk's first page. MRR of the first hit. `pages shown`: distinct pages the top 5 cover.
- Both sets find a labelled page for the same share of points; they disagree on 2 cases (one
  each way). Section chunks rank the page higher but show more pages per answer.
- A section chunk spans up to 5 pages, so `hit` usually favours it; here `hit` equals `strict`
  for both, so the span did not inflate the number.
- 27 cases is small: the 95% interval for 74% is about 55–87%.
- Paired by case: section chunks rank the expected page higher in 9 cases, lower in 2, the same
  in 16 (rank 1: 14 vs 10); a sign-flip test on the reciprocal ranks gives p ≈ 0.01.

## Reproduce

```
scripts/textbook/.venv/Scripts/python scripts/textbook/09_retrieval_eval.py
```

The file's `header` records what produced it: the exact `command`, the `commit` of the code
(`uncommitted_changes` covers `scripts/textbook/` and `backend/app/retrieval/`), the
`embedding_model`, query prefix and `k`, and the `pack`: `pack_sha256` is quoted from
`docs/content-pack-snapshot.json`; `chunks_json_matches_snapshot` checks the local
`textbook/chunks.json` against that snapshot, and `ranked_chunks_equal_pack` checks that the
section chunks ranked here are exactly the pack's chunks. `inputs_sha256` hashes every input
(cases file, scheme points, both chunk sets and their vectors). The one-chunk-per-page baseline
is not in the pack; only its hashes identify it. Same numbers as the first run (`ac28351`).
