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

## Next

- Fix 2–6 in the extraction schema and prompt (`ingestion/`), then rerun these 10 pages and
  compare.
- Decide on Section A only vs. whole papers before the full batch.
- Record thinking tokens separately in `llm_calls` if thinking turns out to be most of the
  output cost; test thinking off vs. low.
- Check the prices on Google's pricing page and update `ONLINE_PRICES`.
