# Textbook ingestion: page filter, labelled blocks and the content pack

Status: agreed Dec 4, 2026. Not built yet. Owner: Hazim. Replaces the detail of
`docs/design-notes.md` §6 "One-off ingestion script" (§6 stays the summary; where they differ,
this file wins). Schedule rows: Hazim's Dec 1 (book maps, pilot), Dec 2 (batch), Dec 3
(chunks, hybrid search), Dec 4 (QA report, `scheme_point_pages`, content pack).

## Problem

The two Biology textbooks (KSSM Form 4 and Form 5, English) must become retrieval chunks for
the Ask box, explanations, the textbook viewer and the scheme point → page links. The PDFs are
large (F4: 320 pages, 238 MB; F5: 307 pages, 79 MB) and copyrighted.

Two things to avoid:

1. **Noise in retrieval (the main reason for the filters).** Much of each book is questions
   without answers (Formative Practice, Summative Practice, HOTS, Brainstorm!, activities) or
   material that only restates the main text (Summary, Memory Flashback, Self Reflection).
   A question like "State three factors affecting…" is close to a student's question in
   embedding space but contains no answer, so it pushes real passages out of the top results.
2. **Paying twice, or paying for pages we throw away.** The whole run is a few dollars, but
   reruns after prompt changes are the real cost risk.

Every chunk must still say which printed page it came from, so a citation can open the real
page in the viewer (design-notes §3 step 5, §19 "Ask about this question", §21). Highlighting
the cited passage on the page is a stretch goal; the data for it is kept from the start
(see "Word positions").

## Measured facts (Dec 3, 2026)

Measured from the PDFs' text layer (`pdftotext -layout`), with spot checks.

| | Form 4 | Form 5 |
|---|---|---|
| File (in `textbooks/`, never committed) | `Biology Form 4 (DLP) - final.pdf` | `Biology Form 5 KSSM.pdf` |
| PDF pages | 320 | 307 |
| Text layer | on every page | on every page |
| Contents pages (PDF) | 5–6 | 5–7 |
| Preface listing the special features (PDF) | 3 | 8–9 |
| **Offset: PDF page = printed page + n** | **+6** (every body page, PDF 8–320) | **+10** (every body page, PDF 11–306). design-notes §6 said +11: wrong for this file |
| Theme pages (PDF) | 7, 131 | 11, 151, 237 |
| Glossary, references, index (PDF) | 317–320 | 303–307 |
| End-of-chapter pages | Summary, Self Reflection, Summative Practice (2–4 pages) | Memory Flashback, Self-reflection, Summative Practice (2–4 pages) |
| Chapter opener | 1–2 pages per chapter | 2 pages per chapter (title page + intro story with "Keywords") |
| Pages with overprinted, garbled text in the text layer | ~28 body pages | ~12 body pages |

Spot checks: F5 PDF 60/100/200/300 print 50/90/190/290; F4 PDF 60/200/300 carry InDesign
footers 54/194/294; F5 contents "Chapter 4 … 74" → opener at PDF 84; F4 contents
"13 … 244" → opener at PDF 250.

**Garbled text:** some headings are printed twice on top of each other (an outline or shadow
effect), so the text layer interleaves the letters, e.g. "PFroarkmtisatFivoermParaticftice"
(F5, a "Formative Practice" heading). It mostly hits feature headings, the very words needed to
label boxes. Body paragraphs are mostly clean.

**F5's contents text is unreliable for chapters 8–13:** the two columns come out misaligned in
the text layer. The book maps are written by hand from the contents **page images**, then
checked by code (below).

**Page filter result (estimate):** about **450 of 627** pages are kept (F4 ≈ 230, F5 ≈ 220).

## Technical plan

1. **Book map per book (hand-written YAML):** chapters, sections with their printed start
   pages (from the contents page) and the offset. Kept pages = from each section's start page
   up to the page before the chapter's end matter. Skipped: front matter, theme pages, chapter
   openers, end-of-chapter pages, glossary, references, index. A check step compares the map
   with the text layer (chapter openers and end-matter headings found by code) and fails
   loudly on a mismatch. Nothing is paid for until the check passes.
2. **Render** kept pages at **150 dpi**: PNG for the model, WebP for the viewer. At the same
   time, extract the page's **text blocks and word positions** from the PDF text layer.
   Both are free.
3. **Extract with Gemini, one call per page** (`gemini-3.5-flash`, through the team's
   `app/llm/gateway.py`, purpose `extraction_textbook`, high media resolution). The request
   holds the page image **plus the numbered text blocks** from step 2. The model returns:
   - a **label** for every block (main text, heading, figure caption, table, or which special
     feature);
   - **corrected text only for blocks whose text-layer text is garbled** or does not match the
     image;
   - for each informative figure: caption, description and labels;
   - section numbers and learning-standard codes printed on the page;
   - the printed page number.

   The model does not retype clean text. That cuts output tokens (the expensive part) and
   keeps the text exactly as printed. The model never decides what is kept:
   **`rules.yaml` decides**, in code (design-notes §6 "Block filter").
4. **Thinking at the lowest level the model accepts.** Thinking tokens are billed as output
   tokens and could double the cost. The gateway has no thinking setting today (see
   "Dependencies").
5. **Online calls, not batch.** Batch is half price on Vertex but needs a Cloud Storage
   bucket, job polling and a different resume path, to save about $2–5. Online calls with
   2–3 requests at a time are enough.
6. **Resumable, never paying twice:** one result file per page, keyed by everything that
   changes the model's answer. The raw response is always saved, so a bug in our own parsing
   never needs a new call. A `--max-cost` limit stops the run.
7. **Pilot first (12 pages, two variants)** to settle the prompt, the schema and the variant
   (image only vs. image + text blocks) before the full run.
8. **Downstream is pure code:** select and clean blocks with `rules.yaml`, chunk, embed
   locally, QA report, scheme point → chunk links, content pack for `load_content`.

## Alternatives considered

| Alternative | Why it lost |
|---|---|
| Image only: the model retypes every word (design-notes §6 as first written) | About 3–5× the output tokens, and OCR-style errors in key terms. Kept as the pilot's comparison variant and as the fallback if text blocks turn out unreliable. |
| Text layer only, no model (label boxes by their headings) | Free, but no figure descriptions, and the feature headings are exactly the garbled text. Used only as a cheap baseline in the pilot report. |
| Batch API | Saves about $2–5 in total; costs setup time (bucket, polling, a second resume path). Revisit only if the pilot's cost per page is far above the estimate. |
| Ingest every page and filter blocks only | Pays for ~175 pages that are wholly excluded, and a missed label on those pages puts questions into the index. |
| Generate the book map from the contents text | F5's contents text layer is misaligned for chapters 8–13. Hand-written map + code check is safer. |
| Higher dpi (200+) | With a fixed media resolution, more pixels should not add tokens, only disk space and upload time; 150 dpi is enough for body text. The pilot confirms the token count. |
| Rendering with `pypdf` | Crashed on an F4 page ("maximum number of tokens per stream"). |

## Dependencies and open questions

| # | Item | Who | Blocking? |
|---|---|---|---|
| D1 | **Thinking setting in the gateway:** add an optional `thinking_level` (or budget) argument to `LlmGateway.generate`, passed into the request config. `app/llm/` is Khayyum's. | Khayyum (or Hazim with his OK) | No: the pilot can run without it; cost is then measured with default thinking and the high-case budget still fits. |
| D2 | **Gateway retries:** the gateway retries once (HTTP 429 and 5xx). The script does not add its own loop around a call: a page that still fails is logged and picked up by the next run (resumable). | — | No |
| D3 | **`content/` ignored on `main`:** `/content/` is in `.gitignore` only on `skeleton/demo-seed`. Until that merges, add `content/` to `.git/info/exclude` before the first run. | Hazim | Yes, before any output is written |
| D4 | **Highlight boxes into the app:** `ChunkRow` in `load_content.py` forbids extra fields, and `textbook_chunks` has no column for positions. Options: (a) a `boxes` JSON column + `ChunkRow` field (migration: Khayyum); (b) a separate pack file loaded into a new table. Stretch goal: the ingestion keeps the data either way, so deciding later costs no rerun. | Khayyum + Amirul (viewer) | No |
| D5 | **PDF library licence:** PyMuPDF (`pymupdf`) is AGPL. It is used only in this offline script (its own `scripts/textbook/requirements.txt`, not the backend's), never in the deployed app. | Khayyum to confirm | No |
| Q1 | **Experiments and activities:** F4 Activity Zone and F5 activities (Experiment, Inquiry, Simulation…) hold both content (aim, variables, results) and unanswered questions. SPM Section A often asks about experiments. They get their own label (`activity`); `rules.yaml` drops them at first. The QA report's scheme-point support check decides; flipping the rule needs no new extraction. | Hazim, after the QA report | No |
| Q2 | **Model choice:** Vertex now lists newer Flash models (3.6, 3.7) at introductory prices. Staying on `gemini-3.5-flash` keeps one model across the team's extraction. Khayyum's call. | Khayyum | No |
| Q3 | The name of F5's "tips for students to memorise" feature (preface, PDF 8) is not readable in the text layer; read it from the page image when writing the label list. | Hazim | No |

## Detailed implementation

### Files

```
scripts/textbook/                     (Hazim; committed)
  README.md                           how to run each step, in order
  requirements.txt                    pymupdf, pyyaml, pydantic, fastembed, rank-bm25 (pinned)
  book_map/form4.yaml, form5.yaml     hand-written (below)
  rules.yaml                          keep / drop per block label
  prompt.md                           the extraction prompt (versioned, see "Cache key")
  00_check_map.py                     book map vs. text layer; no network
  01_render.py                        kept pages → PNG + WebP + text blocks + word positions
  02_extract.py                       Gemini, one call per page; resumable; --pages, --max-cost
  03_select_clean.py                  apply rules.yaml → clean Markdown per section
  04_chunk_embed.py                   chunks + figure chunks → embeddings
  05_qa_report.py                     checks (below) → report.md
  06_link_scheme_points.py            scheme point → chunks (scheme_point_pages)
  07_pack.py                          write the content pack for load_content

content/textbook-work/                (never committed; see D3)
  form4/pages/{pdf:03d}.png           model input, 150 dpi
  form4/pages/{pdf:03d}.blocks.json   text blocks + word positions from the text layer
  form4/extract/{pdf:03d}.{cache_key}.json      validated result
  form4/extract/{pdf:03d}.{cache_key}.raw.txt   raw model response, always saved
  form4/failed/{pdf:03d}.{cache_key}.json       error or validation failure
  llm_calls.db                        SQLite cost log (the gateway's LlmCall rows)
  form4/sections/ch07/7.3.md          clean Markdown per section (step 3)
  chunks.jsonl, report.md, …
content/pack/textbook/                the content pack (step 7)
```

`trials/`, `textbooks/` and `content/` are never committed (copyrighted).

### Book map (`book_map/form4.yaml`)

```yaml
form: 4
pdf: "textbooks/Biology Form 4 (DLP) - final.pdf"
offset: 6                    # PDF page = printed page + offset
chapters:
  - chapter: 13
    title: Homeostasis and the Human Urinary System
    opener_pages: [244, 245] # printed; skipped
    end_matter_start: 260    # printed; first Summary / Memory Flashback page; skipped to chapter end
    sections:
      - {code: "13.1", title: Homeostasis, start: 246}
      - {code: "13.2", title: The Urinary System, start: 252}
      - {code: "13.3", title: Health Issues Related to the Urinary System, start: 259}
skip_pages: []               # printed; any other wholly excluded page found while checking
```

(Example values for illustration; the real ones come from the contents page images.)
A section runs from its `start` to the page before the next section's start; the last section
runs to the page before `end_matter_start`. A page holding the end of one section and the start
of the next belongs to both. The same file produces `topics.json` (form, chapter, chapter_title,
section_code, title).

`00_check_map.py` fails if: any section start is outside 1..last body page; starts are not in
increasing order; a chapter's opener page lacks its chapter number in the text layer
(F4: "CHAPTER", F5: "<n> Chapter"); `end_matter_start` lacks "Summary" (F4) or "Memory
Flashback" (F5) in its first lines; a kept page's text-layer printed page number ≠ PDF page −
offset. It prints the kept-page count per chapter.

### Rendering and text blocks (`01_render.py`)

- PyMuPDF, 150 dpi. PNG for the model; WebP (quality ~80) for the viewer, named by
  **printed** page: `form4/{printed:03d}.webp` (matches `app/core/files.textbook_page_path`).
- `{pdf}.blocks.json`: `{"pdf_page", "printed_page", "width", "height", "blocks": [{"id": "b1",
  "bbox": [x0,y0,x1,y1], "text": "…", "words": [[x0,y0,x1,y1,"word"], …]}]}`. Coordinates in
  PDF points; the page `width`/`height` lets the viewer scale them. Blocks in reading order as
  PyMuPDF gives them; ids are stable for a given PDF.
- Skips pages whose outputs already exist. No network.

### Extraction request (`02_extract.py`)

Input per page: `prompt.md` (system instruction) + the PNG + the page's blocks as
`[b1] text…` lines. The system instruction holds the list of special features **with the
preface's own descriptions** (F4 PDF 3, F5 PDF 8–9), because the icons are small.

Labels (closed list):

```
main_text | heading | figure_caption | table | equation
feature:<name>     one per special feature in that book's preface, e.g. feature:biological_lens,
                   feature:brainstorm, feature:formative_practice, feature:think_smart,
                   feature:bio_exploration, feature:qr_ar_ict …
activity           experiments and activity boxes (see Q1)
page_furniture     running headers, footers, page numbers, InDesign slug lines, link lines
```

Response schema (Pydantic, validated by the gateway):

```json
{"printed_page": 252,
 "sections": ["13.2"],
 "learning_standards": ["13.2.1"],
 "blocks": [
   {"id": "b3", "label": "main_text", "corrected_text": null},
   {"id": "b7", "label": "feature:brainstorm", "corrected_text": "Brainstorm!"}
 ],
 "figures": [
   {"number": "Figure 13.4", "block_ids": ["b9"], "caption": "…",
    "description": "…", "labels": ["glomerulus", "Bowman's capsule"],
    "decorative": false}
 ]}
```

Rules: every input block id appears exactly once (code checks; a missing or unknown id makes
the result invalid). `corrected_text` only when the block's text is garbled or differs from the
image, else `null`. Decorative images (photos without teaching content, chapter art, QR codes):
`decorative: true`, no description.

**Image-only variant (pilot comparison and fallback):** same schema, but the model returns
blocks it finds itself, each with full `text` and an approximate `bbox` instead of `id` +
`corrected_text`.

### Cache key and resumability

`cache_key` = first 12 hex characters of SHA-256 over: model name, `prompt.md` contents, the
response schema's JSON, media resolution, thinking setting, variant, the PNG's bytes, and the
blocks file's bytes.

- Before a call: if `extract/{pdf}.{cache_key}.json` exists and validates, skip the page.
  Changing the prompt changes the key, so only a deliberate prompt change pays again.
- Write `raw.txt` first, then the validated JSON, each to a temporary name and then renamed
  (no half-written files after a crash).
- A failed call or invalid output: write `failed/…json` (error code, no page text) and move on.
  The next run retries it once more, since `failed/` does not count as done. After 2 failed runs
  for the same key, the page is listed in the report for a manual look.
- Every attempt is logged by the gateway to `llm_calls.db` (model, tokens in/out, cost
  estimate, status), as in Khayyum's `backend/scripts/extraction_pilot.py`.
- `--max-cost USD` (default 15): before each call, sum the logged cost of this run; stop if the
  next call could pass the limit. `--pages 78,84,106` runs only those PDF pages.
- 2–3 requests at a time.
- The project ID comes from `GOOGLE_CLOUD_PROJECT` or the gcloud default, never typed on the
  command line (the session log records commands), as in Khayyum's `gcp_project.py`.

### What can make a rerun necessary

| Change | Paid again? |
|---|---|
| Prompt, schema, model, media resolution, thinking setting, variant | Yes, every page (new cache key) |
| Book map adds pages | Only the new pages |
| Book map removes pages; `rules.yaml`; cleaning; chunking; embedding | No |
| A bug in parsing the response | No: re-parse `raw.txt` |

### Selection and cleaning (`03_select_clean.py`)

- Text per block = `corrected_text` if present, else the text-layer text.
- Keep the blocks whose label `rules.yaml` keeps. Initial rules: keep `main_text`, `heading`,
  `figure_caption`, `table`, `equation`; drop every `feature:*`, `activity` and
  `page_furniture`.
- Join lines broken by layout; strip hyphenation at line ends; keep tables as Markdown tables.
- Assign blocks to sections: by the `sections` printed on the page and the book map's section
  page ranges; a block after a new section heading on a shared page belongs to the new section.
- Output: one Markdown file per section with `<!-- p.252 -->` page markers, plus a positions
  file mapping each kept block to its printed page and bbox (for highlighting, D4).

### Chunking and embedding (`04_chunk_embed.py`)

As design-notes §6 "Chunking": split at numbered sections, ~150–400 words, merge tiny
sections, split long ones at the paragraph nearest the middle, never inside a table. Each
informative figure becomes its own `figure` chunk (caption + description + labels). Each chunk
starts with a context header, `Form 4 › Ch 13 Homeostasis and the Human Urinary System › 13.2
The Urinary System`. Metadata matches `ChunkRow`: `key` (e.g. `f4-13.2-03`,
`f4-13.2-fig-13.4`), `form`, `chapter`, `section_code`, `type` (`text` | `figure` | `table`),
`content`, `page_start`, `page_end` (printed), `learning_standards`. Embeddings:
`bge-small-en-v1.5` via fastembed, locally. Baseline to compare in Reece's retrieval
evaluation: one chunk per page.

### QA report (`05_qa_report.py`)

- Pages: kept per chapter, extracted, failed, invalid; total cost and tokens per page from
  `llm_calls.db`.
- Chunks and words per chapter (a chapter far below the others extracted badly).
- **Stray questions:** any kept chunk where more than a third of its sentences end in "?" or
  start with a numbered instruction ("1. State…", "Explain…"). Points at a missed label.
- Label counts per page; pages with no `main_text` block; blocks with `corrected_text`.
- Every learning standard in the syllabus list has at least one chunk.
- Key terms from `trials/scheme-points.csv` (mandatory terms, alternatives) found in the kept
  text.
- **Scheme-point support:** for each of the 492 scheme points, the best chunk score from
  step 6; list points with weak support, and whether the dropped `activity` or `feature:*`
  blocks would have supported them (decides Q1).
- A random sample of 10 sections, listed for reading side by side with the page images.

### Scheme point → chunks (`06_link_scheme_points.py`)

For each scheme point: query = sub-question stem + point text; hybrid search over the chunks
(BM25 + vector, reciprocal rank fusion), no chapter filter (all 177 sub-questions have
`topic: null`). Keep the top 3 as `rank` 1–3, with the chunk's `page_start` as
`printed_page`. Output rows `{ref, point, chunk_key, printed_page, rank}` (the format
`load_content` reads; key = sub-question ref + point id, e.g. `kl26-8b` + `F1`). The same
search code is `backend/app/retrieval/`'s `search`.

### Content pack (`07_pack.py`) → `content/pack/`

The layout `backend/app/ingestion/load_content.py` reads:

```
topics.json                       from the book maps
textbook/pages.json               [{form, printed_page, pdf_page, image}]  kept pages only
textbook/form4/{printed:03d}.webp
textbook/chunks.json              [{key, form, chapter, section_code, type, content,
                                    page_start, page_end, learning_standards}]
textbook/scheme_point_pages.json  [{ref, point, chunk_key, printed_page, rank}]
```

No extra fields (`load_content` forbids them). Word positions stay in `content/textbook-work/`
until D4 is decided.

### Pilot (`02_extract.py --pages … --variant both`)

12 pages, each in both variants (24 calls, under $1):

| Book | PDF page | What it tests |
|---|---|---|
| F4 | 78 | dense main text (4.1 Water) |
| F4 | 84 | table, chemical formulae, garbled text layer |
| F4 | 106 | Brainstorm! box, garbled overprinted heading |
| F4 | 161 | Biological Lens box in the middle of main text (9.5) |
| F4 | 114 | Activity Zone |
| F4 | 100 | experiment procedure (Q1) |
| F4 | 54 | Millennial Career box |
| F5 | 14 | diagram (Figure 1.1) + learning-standard code 1.1.1 |
| F5 | 15 | full-page table (Table 1.1) |
| F5 | 16 | Formative Practice 1.1 in the middle of the page |
| F5 | 42 | two-column layout |
| F5 | 31 | garbled "Formative Practice" heading |

Hazim checks every block label against the page image and records, per variant: input and
output tokens per page (and how many were thinking tokens), cost per page, latency, labelling
errors, text errors in key terms. Write-up: `docs/textbook-pilot.md` (numbers only, no textbook
text).

**Decision rule:** use image + text blocks if its labelling errors are no more than the
image-only variant's (at most 1 more wrong block over the 12 pages) and its cost per page is
lower. Otherwise image only. Then run the full ~450 pages.

### Cost (for the $49 credit)

Prices from `app/llm/gateway.py` (`gemini-3.5-flash` $1.50 / $9.00 per 1M tokens online).
Input ~1,900–2,300 tokens per page (Khayyum's pilot, high media resolution).

| | Pages | Estimate |
|---|---|---|
| Pilot | 24 calls | < $1 |
| Full run, image + text blocks | ~450 | ~$2–4.5 |
| Full run, image only | ~450 | ~$7.5–11.5 |
| One full rerun (worst case) | ~450 | the same again |

With Hazim's other model use (explanations ~$0.60–2, Ask box ~$1–5), the total is about
$6–17, worst case about $32. A GCP budget alert at ~$25, with credits **excluded** from the
budget's cost, warns before the credit runs out. A budget only alerts; `--max-cost` is what
stops a run.

### Done when

- `00_check_map.py` passes for both books.
- Pilot written up with the variant chosen.
- Every kept page has a valid result (or is listed in the report with a reason).
- The QA report shows no chapter with zero chunks, the stray-question check is reviewed, and
  weak-support scheme points are listed.
- `load_content` loads `content/pack/` into a fresh database without errors, and `search`
  returns sensible chunks for 10 sample scheme points from `trials/scheme-points.csv`.
