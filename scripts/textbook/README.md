# Textbook ingestion scripts

Turns the Form 4 and Form 5 Biology textbooks into the content pack that
`backend/app/ingestion/load_content.py` reads. Design and every rule:
[`docs/plans/textbook-ingestion.md`](../../docs/plans/textbook-ingestion.md).

**Copyright:** the PDFs, rendered pages, extracted text and the content pack are never
committed. The PDFs live in `textbooks/` and all outputs in `content/`. Both must be ignored
before you run anything: `textbooks/` via `.git/info/exclude`; `content/` via `.gitignore` once
`skeleton/demo-seed` has merged, until then via `.git/info/exclude` too.

## Setup (once)

From the repository root (Windows paths shown; on macOS/Linux use `.venv/bin/python`):

```powershell
py -3.12 -m venv scripts/textbook/.venv
scripts/textbook/.venv/Scripts/python -m pip install -r scripts/textbook/requirements.txt
```

Put the two PDFs in `textbooks/` under the names the book maps expect
(`book_map/form4.yaml`, `book_map/form5.yaml`, field `pdf`).

## Steps

| Step | Command | Network | Writes |
|---|---|---|---|
| 00 | `scripts/textbook/.venv/Scripts/python scripts/textbook/00_check_map.py --book 4` | no | nothing |
| 01 | `scripts/textbook/.venv/Scripts/python scripts/textbook/01_render.py --book 4` | no | `content/textbook-work/form4/{png,webp,blocks}/` |

Run each step for both books. Step 00 exits with code 1 and names the chapter and page for
every problem in the book map. Step 01 refuses to run unless `content/` is ignored by git,
skips pages already rendered, and takes `--pages 78,84` (PDF pages) for a subset; a full run
takes about 4 min (Form 4) and 1.5 min (Form 5) and writes about 390 MB. Later steps are added
as they are built.

`labels/form*.yaml` hold each book's closed label list; `rules.yaml` says which labels are kept.
`tests/test_labels.py` fails if a label is in neither list of `rules.yaml`.

### Step 02: extraction (billed)

| Step | Command | Network | Writes |
|---|---|---|---|
| 02 | `scripts/textbook/.venv/Scripts/python scripts/textbook/02_extract.py --book 4 --pages 78,84 --variant both --dry-run` | no | nothing |
| 02 | same with `--live --max-cost 1` instead of `--dry-run` | Vertex AI | `content/textbook-work/form4/{extract,failed}/`, `content/textbook-work/llm_calls.jsonl` |

- **Nothing is sent without `--live`.** `--dry-run` prints each request's cache key, size and
  estimated input tokens, and the run's worst-case cost.
- **Sign-in:** Application Default Credentials (`gcloud auth application-default login`), no
  API key and no `.env`. The project is `GOOGLE_CLOUD_PROJECT` if set, else your gcloud default
  project; it is never passed on the command line (the session log records commands). Location
  `global`. Every call is billed to that project's billing account, so check it is the one
  with the credit.
- **Resumable:** a page with a result is skipped; a saved raw response is parsed again with no
  call; failed pages (`failed/`) are skipped unless `--retry-failed`. Invalid output is never
  retried automatically.
- **`--max-cost`** (USD, default 15) stops the run before a call that could go over it.
  The cost of every attempt is in `llm_calls.jsonl` (no page text).
- An auth error or any other 4xx except 429 stops the whole run (unbilled). If the model
  rejects the thinking level, change `THINKING_LEVEL` in `extraction.py` to `LOW`.

### Steps 03 and 04: clean text and chunks (free, no model calls)

| Step | Command | Network | Writes |
|---|---|---|---|
| 03 | `scripts/textbook/.venv/Scripts/python scripts/textbook/03_select_clean.py --book 4` | no | `content/textbook-work/form4/{sections,positions}/`, `figures.jsonl`, `pages.json` |
| 04 | `scripts/textbook/.venv/Scripts/python scripts/textbook/04_chunk_embed.py` | first run only (model download) | `content/textbook-work/chunks{,_per_page}.{jsonl,npy}` |

- **03** reads each kept page's `blocks`-variant result (the pilot's `image` results are
  ignored) and applies `rules.yaml`. A kept `figure_caption` block stays in the text only when
  it reads like a caption ("Figure 4.1 …"); other text inside a diagram goes to that figure's
  record. Layout breaks and line-end hyphens are joined; table cells become Markdown rows
  (grids wider than 12 columns become plain rows). Output: one Markdown file per section with
  `<!-- p.N -->` before each page's text. Pages with no valid result are listed in `pages.json`
  (`missing`) and in the output; the run goes on. Exit code 1 if a section ends up empty.
- **04** runs for both books at once (run 03 for both first). Every chunk, context header
  included, stays within 480 tokens of `BAAI/bge-small-en-v1.5` (it reads 512) and 400 words;
  sections split at the paragraph nearest the middle, never after a heading, a colon or an
  unfinished sentence when another boundary exists; no overlap; small sections are not merged.
  Tables over 150 words and informative figures get their own chunks. The jsonl rows carry
  exactly `ChunkRow`'s fields; embeddings are in the `.npy` next to them (same row order).
  `chunks_per_page.*` is the one-chunk-per-page baseline for the retrieval evaluation.
  `--no-embed` writes the jsonl only. Exit code 1 if a chunk is over the token cap.
- Queries must be embedded with the same model and its query prefix
  (`Represent this sentence for searching relevant passages: `).

### Steps 06, 05 and 07: links, QA report, content pack (free, no model calls)

Run them in this order: 05 reads 06's output.

| Step | Command | Network | Writes |
|---|---|---|---|
| 06 | `scripts/textbook/.venv/Scripts/python scripts/textbook/06_link_scheme_points.py` | first run only (model download) | `content/textbook-work/links.jsonl` |
| 05 | `scripts/textbook/.venv/Scripts/python scripts/textbook/05_qa_report.py` | first run only | `content/textbook-work/report.md` |
| 07 | `scripts/textbook/.venv/Scripts/python scripts/textbook/07_pack.py` | no | `content/pack/` |

- **06** links every point of `trials/scheme-points.csv` to its top 3 chunks with the app's own
  `search()` (`backend/app/retrieval/search.py`, imported by path; same model and query
  prefix). The query is the point text alone; no chapter filter. Rows:
  `{ref, point, chunk_key, printed_page, rank, score, cosine}`; `printed_page` is the chunk's
  `page_start`. `score` is the fused rank score (only comparable within one point), `cosine`
  the plain similarity used by 05. Exit code 1 if a point gets no link.
- **05** writes the spec's checks to `report.md`: pages and cost per chapter, chunks per chapter,
  stray questions, label counts, sections without chunks, key terms, weak-support points (best
  cosine below `qa.WEAK_COSINE`) and the Q1 check (dropped activity and feature blocks embedded
  in memory). It names chunks by key and page, never their text. `--no-embed` skips Q1.
- **07** rebuilds `content/pack/textbook/` from scratch: `topics.json`, `textbook/pages.json`
  with the viewer images, `textbook/chunks.json` (no vectors) and
  `textbook/scheme_point_pages.json` (no scores). Exit code 1 if a kept page has no image.
  On a machine, load the trial papers first, then the pack
  (`python -m app.ingestion.load_content <pack>`); the app fills the chunk embeddings itself
  (`python -m app.retrieval.index`). With step 08's `explanations.jsonl` present, 07 also
  writes `textbook/scheme_point_explanations.json`.

### Step 08: explanations per scheme point (billed, Flash-Lite)

Run after 06, then rerun 07: **06 → 08 → 07**.

| Step | Command | Network | Writes |
|---|---|---|---|
| 08 | `scripts/textbook/.venv/Scripts/python scripts/textbook/08_explain.py --dry-run` | no | nothing |
| 08 | same with `--live --limit 10` (a sample), then `--live --max-cost 3` | Vertex AI | `content/textbook-work/explanations/`, `explain_calls.jsonl`, `explanations.jsonl` |

- One `gemini-3.5-flash-lite` call per scheme point of `trials/*.json`, with the point's question,
  sub-question, alternatives, mandatory terms, its examiner notes, the fact it explains (F + P),
  and its step-06 chunks as untrusted `<passage>`s. Prompt: `explain_prompt.md` (bump
  `PROMPT_VERSION` in `explain.py` with every edit).
- Code checks each answer: at most 70 words; the `quote` must be in the passage the model names
  (else `quote_not_found`); `passage: null` is accepted as **ungrounded** and listed at the end.
  A missing mandatory term is a warning in the result file.
- `--dry-run` prints the number of calls and the expected and worst-case cost; `--show-prompt`
  prints one full request. Sign-in, project, retries and the 4xx stop are as in step 02.
- **Resumable** per point and cache key; `--retry-failed` calls failed points again (unlike 02,
  no need to move raw files aside). The cost log is `explain_calls.jsonl` (no text), separate
  from step 02's so the QA report's cost table is unchanged.
- `load_content` fills `scheme_points.explanation` only where it is empty: after a prompt
  change, already-loaded databases keep the old text.

### Step 09: retrieval evaluation (free, no model calls)

Top-5 page hits for the section chunks (step 04's `chunks`) against the one-chunk-per-page
baseline (`chunks_per_page`), both ranked by the app's `search()` (design-notes §6). Needs
step 04's output and `trials/scheme-points.csv`, so it runs where those are, not in CI.

| Step | Command | Network | Writes |
|---|---|---|---|
| 09 | `scripts/textbook/.venv/Scripts/python scripts/textbook/09_retrieval_eval.py --sheet 30` | no | `content/textbook-work/retrieval_cases.jsonl` (never overwritten) |
| 09 | `scripts/textbook/.venv/Scripts/python scripts/textbook/09_retrieval_eval.py` | first run only (model download) | `content/textbook-work/retrieval_eval.json` |

- **Labelling.** `--sheet N` picks N scheme points spread over the 5 papers (`--seed`, default
  9) with their text. A person fills each `expected_pages` with the **printed** page(s) that
  teach the point, e.g. `[{"form": 4, "printed_page": 87}]` (several pages = any counts), or
  sets `"no_page": true` if no page does. No AI drafts. Unlabelled and `no_page` cases are left
  out of the rates and counted. A case may give `"query"` instead of `ref` + `point` (e.g. a
  team-written Ask question); `"form"` filters the search. Format: `retrieval_eval.py`.
- **Numbers**, per chunk set: `hit` = an expected page lies inside a top-5 chunk's page span;
  `strict` = an expected page is a top-5 chunk's first page; MRR of the first hit; `pages
  shown` = distinct pages the top 5 cover. A section chunk can span up to 5 pages, so `hit`
  favours section chunks; read it next to `strict` and `pages shown`.
- **Output** `retrieval_eval.json` has ids, pages and numbers only (no textbook or trial
  text), so it can be copied into `eval/` for `docs/evaluation.md`. The sheet itself holds
  scheme-point text and stays under `content/`. `--cases` and `--out` take other paths.
- **Header** (`provenance.py`): the exact command, the commit and whether `scripts/textbook/` or
  `backend/app/retrieval/` had uncommitted changes, the embedding model and query prefix, `k`,
  the pack (`pack_sha256` quoted from `docs/content-pack-snapshot.json`; checked: the local
  `content/pack/textbook/chunks.json` against the snapshot, and the ranked chunks against it),
  and a sha256 of every input file. Commit the code first, then run, so the commit is clean.

## Tests

```powershell
scripts/textbook/.venv/Scripts/python -m pytest scripts/textbook/tests -q
```

The tests use made-up text only, never textbook text.
