# Textbook extraction pilot (2026-12-04)

Pilot of `scripts/textbook/02_extract.py` as specified in `docs/plans/textbook-ingestion.md`
("Pilot", "Cost"). Numbers only; no textbook text. Ground truth, outputs and the scoring script
stay outside the repo (`content/` is not committed).

**Decision: variant `blocks`** for the full run (row 2b). Projected cost $10.41 for 457 pages.

## Setup

| | |
|---|---|
| Model | `gemini-3.5-flash`, location `global`, temperature 0, media resolution high, `max_output_tokens` 8,192 |
| Thinking | `MINIMAL`: accepted by the model; 0 thinking tokens on all 24 calls, so no change to `extraction.py` |
| Pages | the spec's 12 pilot pages: Form 4 PDF 54, 78, 84, 100, 106, 114, 161; Form 5 PDF 14, 15, 16, 31, 42 |
| Calls | 24 (12 pages × 2 variants), two runs (`--max-cost 1` per book) |
| Billing | own GCP project and credit (the project ID is not recorded here) |
| Retries | 4 × HTTP 429, retried automatically, not billed |
| Invalid results | 1: `image`, Form 5 PDF 14, `bad_bbox` (a box with xmin > xmax). Kept in `failed/`, not retried (spec). Its saved text is scored below. |

## Ground truth

Marked before any output existed; the file's SHA-256 was taken before the live run and was
unchanged at scoring time.

- **Lines:** 814 lines from the PDF text layer (words grouped by y within each block); each marked
  keep or drop by hand. 461 keep, 353 drop. No `fixed` or missing lines were added.
- **Key terms:** 57, extracted mechanically, not chosen by a model: the words printed in bold on
  lines marked keep (whole-line bold, i.e. headings, and bare numbers excluded). 0 terms on
  Form 4 PDF 100 (no bold words) and Form 5 PDF 31 (no kept lines).

## Scoring

`03_select_clean.py` does not exist yet, so a stand-in (not committed) builds each variant's
kept text from the blocks whose label is in `rules.yaml` `keep`: text-layer text or
`corrected_text` for `blocks`, the transcribed text for `image`. Text is NFKC-normalised and
line-end hyphenation is joined.

- **Wrong lines:** a truth line counts as kept if the best window of the kept text contains at
  least the threshold share of its words (lines of 1–2 words: exact match only). Wrong = keep
  lines not found + drop lines found. Reported at thresholds 0.5, 0.6 and 0.7.
- **Key-term errors:** a term not found verbatim (case-sensitive) in the kept text.
- **Tokens, cost, latency:** from `llm_calls.jsonl` (billed attempts only).

## Results

### Totals

| | `blocks` | `image` |
|---|---|---|
| Wrong lines @0.5 / 0.6 / 0.7 | 267 / 263 / 265 | 170 / 164 / 169 |
| Wrong lines @0.6, lines of ≥ 3 words only | 70 | 70 |
| Wrong lines @0.6, without Form 4 PDF 84 | **136** | **133** |
| Key-term errors (of 57), case-sensitive / -insensitive | 0 / 0 | 0 / 0 |
| Input / output / thinking tokens (12 pages) | 52,761 / 21,574 / 0 | 39,756 / 16,899 / 0 |
| Cost (12 pages) | $0.2733 | $0.2117 |
| Cost per page → × 457 kept pages | $0.0228 → **$10.41** | $0.0176 → **$8.06** |
| Latency per page, median / max | 8.2 s / 15.1 s | 6.4 s / 12.5 s |
| Invalid results | 0 | 1 |

Total billed for the pilot: $0.485 (both variants).

### Per page (threshold 0.6)

| Book, PDF page | `blocks` wrong (missed / extra) | `image` wrong (missed / extra) | `blocks` in / out tokens | `image` in / out tokens | `blocks` cost | `image` cost |
|---|---|---|---|---|---|---|
| F4 54 | 2 (0 / 2) | 2 (0 / 2) | 3,924 / 845 | 3,278 / 968 | $0.0135 | $0.0136 |
| F4 78 | 23 (0 / 23) | 23 (0 / 23) | 4,450 / 2,033 | 3,278 / 2,004 | $0.0250 | $0.0230 |
| F4 84 | 127 (10 / 117) | 31 (10 / 21) | 6,041 / 4,928 | 3,278 / 1,481 | $0.0534 | $0.0182 |
| F4 100 | 30 (25 / 5) | 30 (25 / 5) | 4,310 / 1,351 | 3,278 / 1,156 | $0.0186 | $0.0153 |
| F4 106 | 5 (0 / 5) | 5 (0 / 5) | 4,251 / 1,658 | 3,278 / 1,682 | $0.0213 | $0.0201 |
| F4 114 | 16 (0 / 16) | 16 (0 / 16) | 4,259 / 1,768 | 3,278 / 1,824 | $0.0223 | $0.0213 |
| F4 161 | 26 (17 / 9) | 25 (17 / 8) | 4,232 / 1,221 | 3,278 / 1,488 | $0.0173 | $0.0183 |
| F5 14 | 3 (1 / 2) | 3 (1 / 2) | 4,422 / 2,519 | 3,362 / 1,645 | $0.0293 | $0.0198 |
| F5 15 | 2 (2 / 0) | 2 (2 / 0) | 4,325 / 860 | 3,362 / 923 | $0.0142 | $0.0134 |
| F5 16 | 14 (2 / 12) | 14 (2 / 12) | 4,021 / 1,399 | 3,362 / 1,121 | $0.0186 | $0.0151 |
| F5 31 | 12 (0 / 12) | 12 (0 / 12) | 4,298 / 1,601 | 3,362 / 1,058 | $0.0209 | $0.0146 |
| F5 42 | 3 (3 / 0) | 1 (1 / 0) | 4,228 / 1,391 | 3,362 / 1,549 | $0.0189 | $0.0190 |

## Applying the decision rule

Rule (spec): `blocks` if its wrong lines ≤ `image`'s + 3 **and** its key-term errors ≤ `image`'s;
stop and rethink if the chosen variant's full run is projected over $15.

- **As measured**, wrong lines are 263 vs 164 at 0.6 (and similar at 0.5 and 0.7), which points
  to `image`.
- **Hand check of the 99 lines where the variants disagree:** 96 are 1-letter lines on Form 4
  PDF 84 (atom symbols in the structural formulae inside a table). Both variants labelled that
  table `table` and kept it. `image` transcribed the formulae compactly (5 one-letter tokens in
  its table text, against about 100 one-letter lines in the text layer), so the matcher scored
  those lines as dropped. This is a measuring artefact, not a difference in what was kept. The
  other 3 disagreements: 2 lines on Form 5 PDF 42 (`image` better), 1 on Form 4 PDF 161
  (`image` better).
- Without Form 4 PDF 84: **136 vs 133** (within + 3); key-term errors 0 vs 0. On lines of ≥ 3
  words the variants tie at 70.
- `blocks` projected at $10.41 (< $15).

**Chosen: `blocks`.** It also keeps the text layer's exact text (no retyping) and word
positions (D4), and it had no invalid results. It costs $2.35 more than `image` for the full run;
the spec's cost table expected the opposite (the block lines add about 1,000 input tokens per
page, and on table-heavy pages `blocks` also returns more output).

## Truth vs `rules.yaml` (same for both variants)

Most remaining wrong lines are lines where the ground truth and `rules.yaml` disagree, so both
variants make them. Exact counts for `blocks` (each truth line mapped to its block's label;
565 of 814 lines agree):

| Truth | Model label (rule) | Lines | Pages |
|---|---|---|---|
| drop | `table` (keep) | 118 | F4 84 (formula symbols inside a table) |
| drop | `figure_caption` (keep) | 59 | F4 78, 100, 106, 114, 161; F5 14, 16, 31: figure captions, plus text inside diagrams, which has no label of its own |
| keep | `activity` (drop) | 29 | F4 100 (experiment procedure; spec Q1) |
| keep | `feature:*` (drop) | 33 | F4 84 (Our World of Biology, 13), F4 161 (Biological Lens 15, Brainstorm! 5) |
| keep | `page_furniture` (drop) | 10 | F4 161; F5 14, 15, 16, 42 |

Open for the QA step (no re-extraction needed unless the label set changes):

1. **Captions:** the truth dropped figure captions that `rules.yaml` keeps. Decide which is
   intended; changing `rules.yaml` costs nothing.
2. **Text inside diagrams:** there is no label for it, so it is labelled `figure_caption` and
   kept. A new label (dropped) would change the prompt and every request's cache key; a re-pilot
   would cost about $0.25. Not done for the full run.
3. **Q1 (`activity`) and feature boxes:** kept in the truth, dropped by the rules. Settle with the
   QA report's scheme-point check, as the spec plans.

## Limits

- 12 pages chosen for being hard, one run each: error counts are not a page-level error rate for
  the books, and a 3-line margin is within noise.
- Ground truth is one person's marking; key terms come from bold print only.
- The matcher's artefact on Form 4 PDF 84 was found by hand, not measured independently.
