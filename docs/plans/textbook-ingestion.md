# Textbook ingestion: page filter, labelled blocks and the content pack

Status: agreed Dec 4, 2026; revised the same day after a zero-context review. Not built yet.
Owner: Hazim. Replaces, for the textbooks only, the detail of `docs/design-notes.md` §5
"Extraction" (its first two bullets: "no text layer" and "Batch API") and §6 "One-off ingestion
script". Those sections stay as the summary; where they differ, this file wins. Schedule rows:
Hazim's Dec 1 (book maps, pilot), Dec 2 (batch), Dec 3 (chunks, hybrid search), Dec 4 (QA
report, `scheme_point_pages`, content pack).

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
2. **Paying twice, or paying for pages we throw away.** The whole run costs a few dollars, but
   reruns after prompt changes are the real cost risk.

Every chunk must still say which printed page it came from, so a citation can open the real
page in the viewer (design-notes §3 step 5, §19 "Ask about this question", §21). Highlighting
the cited passage on the page is a stretch goal; the data for it is kept from the start
(see "Word positions" in D4).

## Measured facts (Dec 3, 2026)

Measured from the PDFs' text layer (`pdftotext -layout`), with spot checks; confirmed
independently by the review.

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
| Chapters | 15 | 13 |
| End-of-chapter pages | Summary, Self Reflection, Summative Practice (2–4 pages) | Memory Flashback, Self-reflection, Summative Practice (2–4 pages) |
| Chapter opener | 1–2 pages per chapter | 2 pages per chapter (title page + intro story with "Keywords") |
| Pages with overprinted, garbled text in the text layer | ~28 body pages | ~12 body pages |

Spot checks: F5 PDF 60/100/200/300 print 50/90/190/290; F4 PDF 60/200/300 carry InDesign
footers ("….indd 54") 54/194/294; F5 contents "Chapter 4 … 74" → opener at PDF 84; F4 contents
"13 … 244" → opener at PDF 250.

**Garbled text:** some headings are printed twice on top of each other (an outline or shadow
effect), so the text layer interleaves the letters, e.g. "PFroarkmtisatFivoermParaticftice"
(F5, a "Formative Practice" heading). It mostly hits feature headings, the very words needed to
label boxes, and sometimes the end-matter headings the map check looks for. Body paragraphs are
mostly clean.

**F5's contents text is unreliable for chapters 8–13:** the two columns come out misaligned in
the text layer. The book maps are written by hand from the contents **page images**, then
checked by code (below).

**Page filter result (estimate):** about **450 of 627** pages are kept (F4 ≈ 230, F5 ≈ 220).

## Technical plan

1. **Book map per book (hand-written YAML):** chapters, sections with their printed start
   pages (from the contents page) and the offset. Skipped: front matter, theme pages, chapter
   openers, pages that are wholly end matter, glossary, references, index. A check step compares
   the map with the text layer and fails loudly on a mismatch. Nothing is paid for until the
   check passes.
2. **Render** kept pages at **150 dpi**: PNG for the model, WebP for the viewer. At the same
   time, extract the page's **text blocks and word positions** from the PDF text layer.
   Both are free.
3. **Extract with Gemini, one call per page** (`gemini-3.5-flash`, Vertex AI, location
   `global`, high media resolution), through **a small client inside the script, not the team
   gateway** (D6 says why). The request holds the page image **plus the numbered text blocks**
   from step 2. The model returns:
   - a **label** for every block, from a closed list per book (main text, heading, figure
     caption, table, or which special feature);
   - **corrected text only for blocks whose text-layer text is garbled** or does not match the
     image;
   - for each informative figure: caption, description and labels;
   - section numbers and learning-standard codes printed on the page;
   - the printed page number.

   The model does not retype clean text. That cuts output tokens (the expensive part) and
   keeps the text exactly as printed. The model never decides what is kept:
   **`rules.yaml` decides**, in code (design-notes §6 "Block filter").
4. **Thinking at the lowest level the model accepts**, set in the request. Thinking tokens are
   billed as output tokens; they are logged separately so the pilot can see them.
5. **Online calls, not batch.** Batch is half price on Vertex but needs a Cloud Storage
   bucket, job polling and a different resume path, to save about $3–5. Online calls with
   3 requests at a time are enough.
6. **Resumable, never paying twice:** one result file per page, keyed by a hash of the exact
   request. The raw response is saved before it is parsed, so a parsing bug is fixed by
   re-parsing, never by a new call. Invalid output is never retried automatically. A
   `--max-cost` limit stops the run.
7. **Pilot first (12 pages, two variants)** to settle the prompt, the schema and the variant
   (image only vs. image + text blocks) before the full run.
8. **Downstream is pure code:** select and clean blocks with `rules.yaml`, chunk, embed
   locally, QA report, scheme point → chunk links, content pack for `load_content`.
   The pack carries no vectors; the app embeds chunks itself (D7).

## Alternatives considered

| Alternative | Why it lost |
|---|---|
| Image only: the model retypes every word (design-notes §6 as first written) | About 2–3× the output tokens, and OCR-style errors in key terms. Kept as the pilot's comparison variant and as the fallback if text blocks turn out unreliable. |
| Text layer only, no model (label boxes by their headings) | Free, but no figure descriptions, and the feature headings are exactly the garbled text. Used only as a cheap baseline in the pilot report. |
| Call the team gateway (`app/llm/gateway.py`) | It validates inside and throws the raw answer away, retries invalid output at full price, adds thinking tokens into output tokens, and has no thinking setting (D6). Changing it is Khayyum's code, a day before feature freeze. |
| Batch API | Saves about $3–5 in total; costs setup time (bucket, polling, a second resume path). Revisit only if the pilot's cost per page is far above the estimate. |
| Ingest every page and filter blocks only | Pays for ~175 pages that are wholly excluded, and a missed label on those pages puts questions into the index. |
| Generate the book map from the contents text | F5's contents text layer is misaligned for chapters 8–13. Hand-written map + code check is safer. |
| Higher dpi (200+) | With a fixed media resolution, more pixels should not add tokens, only disk space and upload time; 150 dpi is enough for body text. The pilot confirms the token count. |
| Vectors in the content pack | `ChunkRow` forbids extra fields and `load_content` never sets `embedding`; the app needs the embedding model anyway for queries (D7). |
| Rendering with `pypdf` | Crashed on an F4 page ("maximum number of tokens per stream"). |

## Dependencies and open questions

| # | Item | Who | Blocking? |
|---|---|---|---|
| D3 | **`content/` ignored on `main`:** `/content/` is in `.gitignore` only on `skeleton/demo-seed`. Until that merges, add `content/` to `.git/info/exclude` before the first run. | Hazim | Yes, before any output is written |
| D4 | **Highlight boxes into the app:** `ChunkRow` in `load_content.py` forbids extra fields, and `textbook_chunks` has no column for positions. Options: (a) a `boxes` JSON column + `ChunkRow` field (migration: Khayyum); (b) a separate pack file loaded into a new table. Stretch goal. Word positions are kept in `blocks.json` and the positions file of step 3, and are **not** part of the cache key, so deciding later costs no rerun. | Khayyum + Amirul (viewer) | No |
| D5 | **PDF library licence:** PyMuPDF (`pymupdf`) is AGPL. It is used only in these offline scripts, never in the deployed app. | Khayyum to confirm | No |
| D6 | **Own Vertex client instead of the gateway.** Tell Khayyum: the textbook run's cost is logged in `content/textbook-work/llm_calls.jsonl`, not in the `llm_calls` table, and summed in `docs/textbook-pilot.md` and the QA report. If he prefers, the gateway can later gain raw-text return, `thoughts_token_count` and a thinking setting, and the script can switch; the cache key does not change. | Hazim (tell Khayyum) | No |
| D7 | **Chunk embeddings in the app:** `backend/app/retrieval/` (Hazim's, schedule row 2c/3a) fills `textbook_chunks.embedding` for every row where it is NULL, with the same model as `04_chunk_embed.py` (`BAAI/bge-small-en-v1.5` via fastembed, same version pinned in both requirement files), when the index is first built after `load_content` (or ahead of time with `python -m app.retrieval.index`). Built on `retrieval/hybrid-search`: `search.py` (pure, numpy only) and `index.py` (database side, `search_textbook()`). | Hazim | Blocks `06` and "Done when" |
| D8 | **Load order:** `load_content` rejects a `scheme_point_pages` row whose sub-question and point are not already in the database. Khayyum's 5 papers must be loaded before the textbook pack. | Khayyum (papers) | Blocks the final load test |
| Q1 | **Experiments and activities:** F4 Activity Zone and F5 activities (Experiment, Inquiry, Simulation…) hold both content (aim, variables, results) and unanswered questions. SPM Section A often asks about experiments. They get their own label (`activity`); `rules.yaml` drops them at first. The QA report's scheme-point support check decides; flipping the rule needs no new extraction. | Hazim, after the QA report | No |
| Q2 | **Model choice:** Vertex now lists newer Flash models (3.6, 3.7) at introductory prices. Staying on `gemini-3.5-flash` keeps one model across the team's extraction. Khayyum's call. | Khayyum | No |
| Q3 | The exact printed names of F5's features "Innovations in Malaysia…" and "tips for students to memorise" (preface, PDF 8) are not readable in the text layer; read them from the page image when writing `labels/form5.yaml`. **Settled (Dec 4):** "Innovation in Malaysia" and "MEMORI Tips". | Hazim | No (done) |
| Q4 | **Budget:** design-notes §5 says the $50 credit also pays for the VM and live marking. The cost table below covers only this pipeline. | Hazim + Reece | No |

(D1 and D2 of the first version, the gateway's thinking setting and retries, are replaced by D6.)

## Detailed implementation

### Build base and environment

- **Branch:** `ingestion/textbook`, off `main`. Scripts 00–05 and 07 import nothing from
  `backend/`. `06` imports only `backend/app/retrieval/search.py` (a pure module, D7). The final
  load test ("Done when") runs `load_content` from `skeleton/demo-seed` (or `main` once it has
  merged); rebase this branch onto `main` after that merge.
- **Python:** a separate venv at `scripts/textbook/.venv` (ignored), Python 3.12, from
  `scripts/textbook/requirements.txt` (pinned): `pymupdf`, `pyyaml`, `pydantic`, `google-genai`,
  `fastembed`, `rank-bm25`, `numpy`. `06` adds `backend/` to `sys.path` to import the search
  module, so that module may depend only on these packages.
- **GCP:** Application Default Credentials; project from `GOOGLE_CLOUD_PROJECT` or the gcloud
  default (never typed on the command line, since the session log records commands, as in
  Khayyum's `backend/scripts/gcp_project.py`); location `global` (the paper pilot found
  `gemini-3.5-flash` not served in `us-central1`; regional endpoints also cost 10% more).
- **Safety flags** on `02_extract.py`, as in Khayyum's `extraction_pilot.py`: nothing is sent
  without `--live`; `--dry-run` builds and prints the requests' sizes and cache keys only.

### Files

```
scripts/textbook/                     (Hazim; committed)
  README.md                           how to run each step, in order
  requirements.txt
  book_map/form4.yaml, form5.yaml     hand-written (below)
  labels/form4.yaml, form5.yaml       the closed label list per book (below)
  rules.yaml                          keep / drop per label
  prompt.md                           the extraction instruction ({labels} filled per book)
  00_check_map.py                     book map vs. text layer; no network
  01_render.py                        kept pages → PNG + WebP + text blocks + word positions
  02_extract.py                       Gemini, one call per page; resumable
  03_select_clean.py                  apply rules.yaml → clean Markdown per section
  04_chunk_embed.py                   chunks + figure chunks → embeddings (offline use only)
  05_qa_report.py                     checks (below) → report.md
  06_link_scheme_points.py            scheme point → chunks (scheme_point_pages)
  07_pack.py                          write the content pack for load_content

content/textbook-work/                (never committed; see D3)
  form4/png/{pdf:03d}.png             model input, 150 dpi
  form4/webp/{printed:03d}.webp       viewer image, by printed page
  form4/blocks/{pdf:03d}.json         text blocks + word positions from the text layer
  form4/extract/{pdf:03d}.{key}.raw.json    raw response + usage, always written first
  form4/extract/{pdf:03d}.{key}.json        parsed and checked result
  form4/failed/{pdf:03d}.{key}.json         error code, no page text
  llm_calls.jsonl                     one line per attempt (cost log)
  form4/sections/ch07/7.3.md          clean Markdown per section (step 3)
  form4/positions/{printed:03d}.json  kept blocks with bbox per printed page (for D4)
  chunks.jsonl, chunks_per_page.jsonl, report.md, links.jsonl
content/pack/                         the content pack (step 7)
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
    end_matter_start: 260    # printed; first page whose top is end matter; skipped to chapter end
    sections:
      - {code: "13.1", title: Homeostasis, start: 246}
      - {code: "13.2", title: The Urinary System, start: 252}
      - {code: "13.3", title: Health Issues Related to the Urinary System, start: 259}
    check_exempt: []         # [end_matter] and/or [section:13.2] when a heading is garbled; checked by eye
skip_pages: []               # printed; any other wholly excluded page found while checking
```

Chapter 13's opener (244), section starts and `end_matter_start` (PDF 266 = printed 260) are
real values from the contents page and the text layer; the second opener page (245) is not yet
verified. Every other value comes from the contents page images.

**Page rules:**
- A section's pages run from its `start` up to and including the next section's `start` page.
  The two ranges share that page; which section a block belongs to is decided per block in
  step 3. The last section runs to `end_matter_start − 1`.
- `end_matter_start` is the first page whose **top** is end matter (Summary / Memory
  Flashback). If end matter starts lower down a page, that page is still kept and the block
  filter drops the end-matter blocks (`feature:summary`).
- The same file produces `topics.json` (form, chapter, chapter_title, section_code, title).

**`00_check_map.py`** fails, naming the chapter, if:
- a section `start` is outside the chapter, or starts are not in increasing order;
- the first opener page's text contains neither the chapter number next to "Chapter" (either
  order, with or without a space: the F4 text layer has "CHAPTER10") nor the chapter's full
  title together with its number as a whole word (F5 openers often draw "Chapter" as artwork);
- a section's `start` page does not contain its code and its title, with a garble-tolerant
  match (letters of the phrase appear in order, case-insensitive, other characters allowed
  between them, within 40 characters more than the phrase's length). This catches a start page
  misread from the contents, whose page-number column is shifted in places in both books;
- the text in the top third of `end_matter_start`'s page (by position, not line order: PyMuPDF
  and `pdftotext` order lines differently) contains none of the book's end-matter headings:
  F4 "Summary", "Self Reflection", "Summative Practice"; F5 "Memory Flashback",
  "Self-reflection", "Summative Practice" (an exact match passes; a loose one is listed for a
  check by eye). F4's Summary often starts lower on a page under main text (chapters 2 and 4);
  that page is kept and `end_matter_start` is the next page, which opens with Self Reflection.
  `check_exempt: [end_matter]` skips this test for that chapter and lists it in the output for
  a check by eye;
- for any kept page, the expected printed number (PDF page − offset) is not a whole word in the
  text blocks of the page's top or bottom 12%, by position (F4 pages also carry an InDesign
  line "….indd NN"; it counts). Line order is not used: PyMuPDF put F5 p.114's number in the
  middle of the page text.

It prints kept pages per chapter and the total. The first version of this test found the
expected number on every body page of both books.

### Labels (`labels/form4.yaml`, `labels/form5.yaml`)

One closed list per book, so each book gets its own response schema (a `Literal` of its labels).
Shared labels: `main_text`, `heading`, `figure_caption`, `table`, `equation`, `activity`,
`page_furniture` (running headers, footers, page numbers, InDesign lines, link lines). Then one
`feature:*` label per special feature, each with the preface's own description, which goes into
the prompt:

| Form 4 preface (PDF 3) | Label | Form 5 preface (PDF 8–9) | Label |
|---|---|---|---|
| Biological Lens | `feature:biological_lens` | Formative Practice | `feature:formative_practice` |
| Our World of Biology | `feature:our_world_of_biology` | Think Smart | `feature:think_smart` |
| Brainstorm! | `feature:brainstorm` | Career Tips | `feature:career_tips` |
| Malaysian Innovation | `feature:malaysian_innovation` | History Corner | `feature:history_corner` |
| Millennial Career | `feature:millennial_career` | Bio Exploration | `feature:bio_exploration` |
| STEM Bulletin | `feature:stem_bulletin` | Bio Application | `feature:bio_application` |
| Across the Fields | `feature:across_the_fields` | Malaysian Scientist | `feature:malaysian_scientist` |
| HOTS questions | `feature:hots` | Term Analysis | `feature:term_analysis` |
| Take Note! | `feature:take_note` | Innovation in Malaysia | `feature:malaysian_innovation` |
| Formative Practice | `feature:formative_practice` | MEMORI Tips | `feature:memory_tip` |
| Summative Practice | `feature:summative_practice` | 21st Century Mind (HOTS) | `feature:hots` |
| Summary | `feature:summary` | Memory Flashback | `feature:summary` |
| Self Reflection | `feature:self_reflection` | Self-reflection | `feature:self_reflection` |
| AR / QR boxes | `feature:qr_ar_ict` | QR (Info, Video, Activity, Quiz), AR 3D animation | `feature:qr_ar_ict` |
| Activity Zone | `activity` | Summative Practice | `feature:summative_practice` |
| | | Activities: Experiment, Inquiry, Simulation, Visit, STEM, Green Technology, 21st Century Learning | `activity` |

`rules.yaml` at first: keep `main_text`, `heading`, `figure_caption`, `table`, `equation`;
drop `activity`, `page_furniture` and every `feature:*`.

### Rendering and text blocks (`01_render.py`)

- PyMuPDF, 150 dpi, kept pages only. PNG for the model; WebP (quality 80) for the viewer.
- `blocks/{pdf}.json`: `{"pdf_page", "printed_page", "width", "height", "blocks": [{"id": "b1",
  "bbox": [x0,y0,x1,y1], "text": "…", "words": [[x0,y0,x1,y1,"word"], …]}]}`. Coordinates in
  PDF points, origin top-left; `width`/`height` let the viewer scale them. Blocks in PyMuPDF's
  reading order; ids `b1…bN` in that order. Empty blocks are dropped.
- Skips pages whose outputs already exist. No network.

### Extraction request (`02_extract.py`)

Flags: `--book 4|5`, `--pages 78,84` (PDF pages; must be kept pages in the map),
`--variant blocks|image|both`, `--live` / `--dry-run`, `--max-cost USD` (default 15),
`--retry-failed`, `--concurrency 3`.

**Request (variant `blocks`):**
- system instruction: `prompt.md` with the book's label list and descriptions filled in;
- user content: the PNG, then the page's blocks as lines `[b1] text…` (text-layer text,
  whitespace collapsed);
- config: JSON output with the book's response schema; media resolution high;
  thinking at the lowest level the model accepts; `max_output_tokens` 8,192; temperature 0.

**Response schema (variant `blocks`):**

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

Checks in code after parsing: every input block id appears exactly once; labels come from the
book's list; `printed_page` equals PDF page − offset (a mismatch is a warning in the report,
not a failure). `corrected_text` only when the block's text is garbled or differs from the
image, else `null`. Decorative images (photos without teaching content, chapter art, QR codes):
`decorative: true`, no description.

**Variant `image` (pilot comparison and fallback):** no block lines in the request; the
schema's `blocks` become `[{"label", "text", "bbox"}]`, where the model transcribes every block
and gives `bbox` as `[ymin, xmin, ymax, xmax]` in 0–1000 page units (Gemini's convention);
code converts it to PDF points.

**Retries:** HTTP 429, 5xx and network errors: up to 3 tries per call with waits of 2, 8 and
30 seconds (these are not billed). Timeouts: 1 retry. Invalid output (unparseable JSON or a
failed check): **no automatic retry**; the raw response is already saved; the page goes to
`failed/`. Auth errors stop the run.

### Cache key and resumability

`key` = first 12 hex characters of SHA-256 over the **exact request**: model name, location,
system instruction text, user text (the `[bN]` lines, or nothing for variant `image`), PNG
bytes, the response schema's JSON, media resolution, thinking setting, `max_output_tokens`,
temperature. Word positions are not in the request and not in the key (D4).

- Before a call: if `extract/{pdf}.{key}.json` exists, skip the page. If only
  `{key}.raw.json` exists, re-parse it; no call.
- After a call: write `{key}.raw.json` (the response text plus `usage_metadata`: prompt,
  candidates, thoughts and cached token counts), then parse and check, then write
  `{key}.json`. Each file is written to a temporary name and then renamed.
- A page in `failed/` for the current key is skipped unless `--retry-failed` is given.
- **Cost log** `llm_calls.jsonl`, one line per attempt: `run_id` (a UUID per script run),
  time, book, pdf_page, variant, key, model, input, output, thinking and cached tokens, cost,
  latency, status, error code. Never the page text. Cost uses the prices in the script
  (`gemini-3.5-flash` $1.50 / $9.00 per 1M input / output tokens online, from
  `app/llm/gateway.py`'s `ONLINE_PRICES`, with thinking billed as output). Lines are appended
  under a lock (3 threads).
- **`--max-cost`:** before each call, spent (this `run_id`'s logged cost) + calls in flight ×
  worst case per call must stay under the limit, else the run stops cleanly. Worst case per
  call = 2 billed attempts (a timeout and its retry; 429/5xx tries are not billed) × (5,000
  input tokens × $1.50/M + 8,192 output tokens × $9/M) ≈ $0.16.

### What can make a rerun necessary

| Change | Paid again? |
|---|---|
| Prompt, label list, schema, model, location, media resolution, thinking setting, variant, `max_output_tokens`, temperature | Yes, for every page whose request changed (new key) |
| Book map adds pages | Only the new pages |
| Book map removes pages; `rules.yaml`; cleaning; chunking; embedding; word positions | No |
| A bug in parsing or checking the response | No: re-parse `raw.json` |

### Selection and cleaning (`03_select_clean.py`)

- Text per block = `corrected_text` if present, else the text-layer text.
- Keep the blocks whose label `rules.yaml` keeps.
- Join lines broken by layout; strip hyphenation at line ends; keep tables as Markdown tables.
- **Section of a block:** blocks on a page belong to the section whose range holds the page;
  on a page shared by two sections, blocks before the new section's `heading` block (matching
  its code, e.g. "13.2") belong to the earlier section, the rest to the new one.
- Output: one Markdown file per section with `<!-- p.252 -->` page markers, and
  `positions/{printed}.json` with every kept block's id, section and bbox (for D4).

### Chunking and embedding (`04_chunk_embed.py`)

As design-notes §6 "Chunking": split at numbered sections, ~150–400 words, merge tiny
sections, split long ones at the paragraph nearest the middle, never inside a table. A table
stays inside its text chunk unless it alone is over 150 words; then it is its own `table`
chunk. Each informative figure becomes its own `figure` chunk (caption + description + labels).
Each chunk starts with a context header, `Form 4 › Ch 13 Homeostasis and the Human Urinary
System › 13.2 The Urinary System`. Fields match `ChunkRow`: `key` (`f4-13.2-03`,
`f4-13.2-fig-13.4`, `f4-13.2-tab-13.1`), `form`, `chapter`, `section_code`, `type`, `content`,
`page_start`, `page_end` (printed), `learning_standards`. Embeddings
(`BAAI/bge-small-en-v1.5`, fastembed) are kept in `chunks.jsonl` for `05` and `06` only.

Also writes `chunks_per_page.jsonl` (one chunk per page, same fields): the baseline Reece's
retrieval evaluation compares against (design-notes §6).

### QA report (`05_qa_report.py`)

- Pages: kept per chapter, extracted, failed, invalid; total cost, and input, output and
  thinking tokens per page, from `llm_calls.jsonl`.
- Chunks and words per chapter (a chapter far below the others extracted badly).
- **Stray questions:** any kept chunk where more than a third of its sentences end in "?" or
  start with a numbered instruction ("1. State…", "Explain…"). Points at a missed label.
- Label counts per page; pages with no `main_text` block; blocks with `corrected_text`;
  `printed_page` mismatches.
- Every section code in the book maps has at least one chunk. (The official DSKP list is not
  in the repo; the book map's sections stand in for it.)
- Key terms from `trials/scheme-points.csv` (mandatory terms, alternatives) found in the kept
  text.
- **Scheme-point support:** the best chunk score per scheme point from `06`; points with weak
  support are listed. For Q1, the report also embeds the **dropped** `activity` and `feature:*`
  blocks (in memory only) and lists the weak points those blocks would have supported.
- A random sample of 10 sections, listed for reading side by side with the page images.

### Scheme point → chunks (`06_link_scheme_points.py`)

Input: `trials/scheme-points.csv` (492 points, 177 sub-questions; columns `sub_question_ref`,
`point_id`, `point_text`, …). Its `sub_question_ref` has the same format as
`sub_question_ref()` in `backend/app/ingestion/trial_paper.py` (e.g. `kl26-8b`). The CSV has
no question stem, so the query is the point text alone. Search: `search()` from
`backend/app/retrieval/search.py`:

```
search(query: str, chunks: list[Chunk], vectors: np.ndarray, *, k: int = 5,
       form: int | None = None, chapter: int | None = None,
       query_vector: np.ndarray | None = None) -> list[tuple[Chunk, float]]
```

`query_vector` skips embedding the query (tests use fake vectors); by default the query is
embedded with the bge query prefix. Import it as `from app.retrieval.search import search`.

Pure function: BM25 over chunk contents + cosine similarity over vectors, combined by
reciprocal rank fusion (k = 60). The app's index and this script call the same function. No
chapter filter here (all 177 sub-questions have `topic: null`). Keep the top 3 as `rank` 1–3,
with the chunk's `page_start` as `printed_page`. Output `links.jsonl` rows
`{ref, point, chunk_key, printed_page, rank, score}`.

### Content pack (`07_pack.py`) → `content/pack/`

The layout `backend/app/ingestion/load_content.py` reads:

```
topics.json                       from the book maps
textbook/pages.json               [{form, printed_page, pdf_page, image}]  kept pages only;
                                  image relative to pack/textbook/, e.g. "form4/252.webp"
textbook/form4/{printed:03d}.webp
textbook/chunks.json              [{key, form, chapter, section_code, type, content,
                                    page_start, page_end, learning_standards}]
textbook/scheme_point_pages.json  [{ref, point, chunk_key, printed_page, rank}]
textbook/scheme_point_explanations.json  [{ref, point, explanation}]  only once step 08 has run
```

No extra fields (`load_content` forbids them); no vectors (D7); no word positions (D4).
Loading order on a machine: Khayyum's papers first, then this pack (D8).

### Explanations (`08_explain.py`)

Row 5a: the spec's "explanation" per scheme point, prepared at ingestion with Flash-Lite so that
`GET /verdicts/{id}/explanation` makes no model call. This step only fills the column; the
endpoint and `hint` are Khayyum's (split not agreed as of 2026-12-05). Run order **06 → 08 → 07**.

- **Input per point:** from `trials/*.json` (read with the backend's `TrialPaper`): the question
  stem and diagram description, the sub-question prompt and task, the point's text, alternatives
  and mandatory terms, the examiner notes on this point, and for a P point the fact it explains.
  These are trusted (checked by the admin) and go in plain tags. The point's step-06 chunks
  (rank order, up to 3) are wrapped as untrusted `<passage n="…">` inside `<passages>`, with any
  closing tag inside a passage disarmed.
- **Prompt** (`explain_prompt.md`, version `explain-v2`): one text for every student, so the
  model never comments on an answer. It explains why the point is right in 2–3 sentences of
  ≤ 60 words, using only the point and the passages, with no page numbers. Required key terms
  are used naturally (v1's forced "the key term is …" sentence read badly); for name/label
  questions it says how to recognise the structure or what it does; with no supporting passage
  it only restates the point. Passages are data, not instructions.
- **Output** (JSON schema): `{explanation, passage: 1..n | null, quote}`. **Code checks:**
  truncation; ≤ 70 words; a non-null `passage` needs a quote found in that passage
  (case, spaces, emphasis and curly quotes ignored), else `quote_not_found`. `null` = ungrounded:
  accepted and listed for a spot check. A quote of one word (often just the term itself) is too
  weak to show support: the result is kept as ungrounded, with a `short quote` warning. A missing mandatory term is a warning.
- **Settings:** `gemini-3.5-flash-lite`, location `global`, thinking `MINIMAL`, temperature 0,
  ≤ 512 output tokens; all of them, the system text, the user text and the schema are in the
  cache key.
- **Run rules:** as step 02 (dry run first, `--max-cost`, retries, stop on 4xx), except that
  `--retry-failed` calls again even when a raw response exists. Cost log `explain_calls.jsonl`.
- **Loading:** `load_content` fills `scheme_points.explanation` only where it is empty and fails
  the whole load on an unknown point. An explanation from the paper itself wins; a changed prompt
  needs a fresh database (or the column cleared) to show up.
- **Dry run (2026-12-05):** 492 points, 3 passages each, mean 1.6k input tokens; expected $0.42,
  worst case $2.44.

### Pilot (`02_extract.py --book … --pages … --variant both --live`)

12 pages, each in both variants (24 calls, about $1):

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

**Ground truth first:** before looking at any output, Hazim marks on each page image which
printed lines should be kept (main text, headings, captions, tables) and lists the key terms
on the page.

**Scored per variant**, after `03_select_clean` on the 12 pages:
- **wrong lines** = printed lines kept that should be dropped + lines dropped that should be
  kept (counted against the ground truth, so both variants use the same unit);
- **key-term errors** = key terms missing or misspelled in the kept text;
- input, output and thinking tokens per page, cost per page, latency.

**Decision rule:** use `blocks` if its wrong lines ≤ `image`'s wrong lines + 3 (over all 12
pages) **and** its key-term errors ≤ `image`'s. Otherwise use `image`. Either way, stop and
rethink if the chosen variant's projected full run (cost per page × kept pages) is over $15.

Write-up: `docs/textbook-pilot.md` (numbers only, no textbook text).

### Cost (for the $49 credit)

Prices: `gemini-3.5-flash` $1.50 / $9.00 per 1M input / output tokens online, location
`global` (no regional surcharge). Input measured on exam pages was ~1,900–2,300 tokens; here
the system prompt (label descriptions) and the block lines add more.

| | Input / page | Output / page (incl. thinking) | Cost / page | ~450 pages |
|---|---|---|---|---|
| `blocks`, lowest thinking | 3,000–4,000 | 500–1,000 | $0.009–0.015 | **$4–7** |
| `blocks`, if thinking stays high | 3,000–4,000 | 1,000–2,000 | $0.014–0.024 | $6–11 |
| `image` | 2,500–3,000 | 1,500–3,000 | $0.017–0.032 | $8–14 |
| Pilot (24 calls) | | | | ~$1 |

A full rerun costs the same again. A GCP budget alert at ~$25, with credits **excluded** from
the budget's cost, warns before the credit runs out; a budget only alerts, `--max-cost` is what
stops a run. See Q4: the credit may also pay for the VM.

### Done when

- `00_check_map.py` passes for both books (exempt checks listed and looked at).
- Pilot written up with the variant chosen.
- Every kept page has a valid result, or is listed in the report with a reason.
- The QA report shows no section without a chunk, the stray-question list is reviewed, and
  weak-support scheme points are listed.
- On a fresh database with Khayyum's 5 papers loaded, `load_content content/pack` runs without
  errors; the retrieval index embeds the chunks (D7); `search` returns sensible chunks for 10
  sample scheme points from `trials/scheme-points.csv`.
