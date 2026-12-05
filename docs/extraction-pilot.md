# Extraction pilot (Dec 1)

A first test of page-level extraction on the five selected trial papers, run
through the `llm/` gateway so every attempt was logged in `llm_calls`. Script:
`backend/scripts/extraction_pilot.py`. Outputs (page images, extracted JSON,
`llm_calls.db`, `summary.json`) are in `content/pilot/`, which git ignores
because the page text is copyrighted.

## Setup

- **Pages:** 10, one question page and one scheme page from each paper, picked for variety:

  | Paper | Question page | Scheme page |
  |---|---|---|
  | Kedah 2025 | p4: table + diagram | p9: dense table, a pasted extra point |
  | MRSM 2025 | p11: line graph | p4: tabular scheme, a "reject" note |
  | Kuala Lumpur 2026 | p10: table + step graph | p3: struck-out points, a pasted correction box, highlights |
  | Negeri Sembilan 2026 | p5: skewed grey scan, curve | p9: genetics diagrams in the scheme |
  | Pahang 2026 | p7: table to complete | p6: table scheme |

- **Model:** `gemini-3.5-flash` (`LLM_EXTRACTION_PAPER_MODEL`), Vertex AI, location `global`;
  temperature 0, JSON output with a Pydantic schema, high media resolution.
- **Rendering:** poppler `pdftoppm` at 150 dpi; PNGs of 460 KB to 2 MB. All 10 PDFs are scans
  with no text layer, so extraction has to read the images.

## Measured usage (from `llm_calls`)

| | Pages | Input tokens / page | Output tokens / page (incl. thinking) | Latency | Cost / page (estimate) |
|---|---|---|---|---|---|
| Question pages | 5 | 1,872–1,913 (avg 1,891) | 693–1,450 (avg 1,088) | 3–7 s | avg $0.0126 |
| Scheme pages | 5 | 2,169–2,210 (avg 2,193) | 2,173–4,536 (avg 3,062) | 9–16 s | avg $0.0309 |
| **Total** | 10 pages, **11 attempts** | 20,417 | 20,750 | | **$0.217** |

- One attempt got **HTTP 429** (rate limit) on the 10th call; the gateway's single retry
  succeeded. Both attempts are logged; the failed one used no tokens.
- Output is about 50% of input tokens on question pages and 140% on scheme pages. Output
  costs 6× input, so **scheme pages cost about 2.5× question pages**.
- `llm_calls.output_tokens` combines answer and thinking tokens, so the thinking share
  can't be read from the log.
- **Costs are estimates:** the gateway's price table ($1.50 / $9.00 per million input /
  output tokens for `gemini-3.5-flash`) could not be checked against Google's pricing page
  in this session. Token counts are measured.

**Estimate for the full batch (upper bound: every page of all 10 PDFs):** 170 question pages
and 134 scheme pages, about 615k input and 595k output tokens, **about $6.30** at the same
prices, before retries. Extracting Section A only, or using the Batch API, would cost less.

## What worked

- **10/10 pages returned valid JSON** for the schema on the first successful attempt (no
  `invalid_output`).
- **Question pages were structurally correct on all 5:** question numbers, sub-question labels,
  marks, the "continues from the previous page" flag, command words and answer types (text vs.
  table). The English half of the bilingual text was chosen every time and copied word for word,
  including the source's own grammar slips. The skewed grey Negeri Sembilan scan read as well as
  the clean ones.
- **Scheme structure was mostly right:** points, marks, "any n" rules (`Mana-mana 2P` →
  any 2) and alternatives after "/" and "//". On the genetics page, each bracketed mark
  became one point.
- **Hard cases handled well:**
  - Kuala Lumpur p3: the struck-out points were ignored, and the pasted correction box
    became the point list.
  - Kedah p9: the extra point P6, pasted in a different font, was included.
  - MRSM p4: a Malay "reject" note was captured and linked to its point.
  - Kuala Lumpur p3: the scheme's English translations of the two plants are swapped
    relative to the Malay. The model flagged this in `warnings` and still copied the text as
    printed, as instructed.
- **Images sent as `inlineData.mime_type`** (how google-genai 3.6.1 serializes them) were
  accepted by the live API, which confirms the request format the unit test now allows.

## What failed or needs fixing before the real batch

1. **The first run used `us-central1` and got HTTP 404 on all 10 pages.** This project
   doesn't serve `gemini-3.5-flash` there. No tokens were used, and the gateway didn't
   retry the 404s, as designed. **Use `GOOGLE_CLOUD_LOCATION=global`** (the default).
2. **Diagrams and tables come back as captions, not content.** "Diagram 3.1: a graph of the
   rate of enzyme reaction against temperature" leaves out the peak at 40 °C, which is the
   answer to 3(a). Table cells (Kedah Table 1, Kuala Lumpur Table 1) are missing. The
   marking prompt needs this content, so the schema needs a `diagram_description` that asks
   for axes, values, labels and shape, plus table rows.
3. **`scheme_kind` is unreliable.** "Contoh jawapan / Sample answer" was classified as
   `any_relevant` twice instead of `sample`, and one any-2 list was called `exact`. The
   prompt must define each kind by its cue words ("Contoh jawapan" → sample; "Mana-mana n"
   with a list → any_n; "Terima mana-mana jawapan yang sesuai" → any_relevant).
4. **`mandatory_terms` is over-filled.** Nearly every key word was marked mandatory, though
   none was underlined or bolded on those pages. This would make marking far too strict.
   Mandatory terms should be extracted only when the scheme marks them, and checked by the
   admin.
5. **Labels and point IDs aren't normalized.** Labels came back as `a`, `b(ii)`, `(a)(i)`
   and `3(a)(i)`. One scheme used `M` and `N` as point IDs. All of these fail the
   trial-paper format, so code should normalize them (strip the question number and outer
   brackets; map non-P IDs to P1, P2, … keeping the original as an alternative label).
6. **Corrections aren't flagged.** The pasted correction box and the pasted P6 were used
   correctly, but no warning was raised. The admin needs to see these; the spec's example
   expects a warning.
7. **One invented alternative:** "Iron" was added for "Besi / Ferum". It's correct biology,
   but it isn't on the page. The prompt says to copy exactly; the admin check has to catch
   these.
8. **Rate limit after ~10 sequential calls.** One retry after 1 s was enough here, but a
   300-page batch needs pacing, or job-level retries (`jobs.max_attempts`) on top of the
   gateway's one retry.

## Run 2 (Dec 2): the new prompt and schemas

Same 10 pages, same model and location, with the prompt and schemas in
`app/ingestion/extraction.py` (outputs in `content/pilot/v2/`). Checked against the scans
for the mark-changing items.

| | v1 | v2 |
|---|---|---|
| Pages extracted | 10/10 | **9/10**: Negeri Sembilan scheme p9 got a 429, then its retry timed out at 120 s |
| `scheme_kind` where the scan prints a cue | wrong on 2 of 3 | **right on 3 of 3** (Kedah 4(b) and KL 3(b) "Contoh jawapan" → sample; KL 3(a)(i) list → exact) |
| Mandatory terms | 7 terms on 3 parts (same 4 pages), none marked on the scan | **0**, which matches the scans |
| Invented alternatives | "Iron" for "Besi / Ferum" | **none**; the assembler's printed-text check removed nothing |
| Point ids | M and N | still M and N on MRSM; the assembler renames them P1 and P2, and the reject note follows |
| Caps and marks | right | right on all 8 parts (any 2, any 2P, all) |
| Diagrams and tables | captions only | **contents**: NS graph axes and the 40 °C peak; KL and Kedah table rows; empty answer cells named |
| Corrections flagged | no | still no (KL correction box, Kedah red P6 and Pahang's handwritten "38ATP / 2ATP" were all used correctly, without a warning) |
| Translation problems flagged | KL swap | KL swap, plus "no English printed for Molibdenum" and the Malay-only MRSM reject note |

**Usage (from `llm_calls`, 11 attempts):** 20,391 input and 21,751 output tokens, about $0.226
(estimate) for 9 pages.

| Per page, avg | v1 input | v2 input | v1 output | v2 output | v2 cost (estimate) |
|---|---|---|---|---|---|
| Question pages (5) | 1,891 | 2,023 (+7%) | 1,088 | 1,456 (+34%) | $0.0161 |
| Scheme pages (same 4) | 2,191 | 2,570 (+17%) | 2,997 | 3,618 (+21%) | $0.0364 |

The longer prompt explains the extra input; fuller diagram descriptions and `printed_text`
explain the extra output.

**Still open:**
- **The timeout.** The same page took 10 s in v1. The 120 s attempt logged no tokens, but
  Vertex may still bill a request the client abandoned. A batch needs pacing after 429s and
  job-level retries.
- **`scheme_kind` where no cue is printed.** MRSM 4(b) and Pahang 3(c) are explanations under
  "Jawapan / Answers"; the model said `sample`, while the definition says `exact`. `sample` is
  the fairer way to mark an explanation, so the definition should probably change.
- **Alternatives are inconsistent in form:** whole re-composed rows (Kedah comparison table),
  single words (MRSM 4(b) "mold", "more active"), or left inside `text` (Pahang "2898 kJ / More
  / 38ATP"). Nothing was lost on these pages, but the draft drops `printed_text`, which is the
  most faithful field; the marker should probably see it.

## Working assumptions for question-by-question extraction

For the class prototype, a draft is good enough when checking and correcting
it takes less time than entering the paper by hand. Khayyum checks the first
five papers against the scans, and the admin checks future uploads before
publishing.

- **Shared scheme pages.** A page can be assigned to more than one question.
  The prompt names the target question, and the reviewer confirms that each
  scheme part belongs to that question.
- **Manual page selection.** The person filling in the page map selects every
  page a question needs, including continuation pages and diagrams. The scans
  remain available during review.
- **Eight question rows.** The class version assumes eight Section A questions.
  Filling in the first five maps will confirm that the selected papers fit.
- **Pacing and retries.** Start with one request at a time, a short pause, and
  bounded retries for rate limits and timeouts. Resume from saved results.
- **Re-extraction.** Rebuilding a question may replace edits to that question.
  The exact confirmation behavior for existing edits remains open.

## Next

- Fill in the Section A page maps and test one complete paper pair before
  processing the other four.
- Record thinking tokens separately in `llm_calls` if thinking turns out to be most of the
  output cost; test thinking off vs. low.
- Check the prices on Google's pricing page and update `ONLINE_PRICES`.
