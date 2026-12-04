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

## Tests

```powershell
scripts/textbook/.venv/Scripts/python -m pytest scripts/textbook/tests -q
```

The tests use made-up text only, never textbook text.
