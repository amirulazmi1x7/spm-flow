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

## Tests

```powershell
scripts/textbook/.venv/Scripts/python -m pytest scripts/textbook/tests -q
```

The tests use made-up text only, never textbook text.
