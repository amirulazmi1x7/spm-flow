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

Run step 00 for both books. It exits with code 1 and names the chapter and page for every
problem in the book map. Later steps are added as they are built.

## Tests

```powershell
scripts/textbook/.venv/Scripts/python -m pytest scripts/textbook/tests -q
```

The tests use made-up text only, never textbook text.
