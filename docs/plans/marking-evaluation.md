# Marking evaluation: preparation (Dec 6)

## Problem

The Dec 5 marking work still needs evidence: run the independently labelled **dev** cases, read
every disagreement, change the prompt one version at a time, compare Flash-Lite with Flash and two
thinking levels, then hand one frozen configuration to Reece for the held-out run. Before any of
that can be done honestly, the code needs three things:

1. A way to choose the prompt version and the thinking level, the same way in the worker and in
   the evaluation. Today the prompt is a module constant (`marking-v1` is loaded at import) and no
   thinking setting is sent at all, so each model silently uses its own default.
2. A fixed, reproducible description of a run: which code, cases, content, prompt, model and
   thinking setting produced which numbers.
3. Scoring functions whose denominators are fixed before any result is seen, with failures kept
   visible.

This plan covers that preparation only. It does **not** build the CLI runner, change a prompt or
choose a model (see "Not in this plan").

## Ownership and inputs

- **Reece** owns evaluation: the labelled cases, the dev / held-out split, `eval/`,
  `docs/evaluation.md` and the held-out run (docs/schedule.md). His `eval/cases`
  work (merged into `main` on Dec 6 as 3d05d0a) has the case format in `eval/README.md` and
  `eval/validate_cases.py`; the case files themselves are still local to him. There is no runner
  yet; the one shared runner waits for his reply. His validator reads `eval/cases.jsonl` (both
  splits); the runner must take an explicit dev file and never read `cases.jsonl` or `test.jsonl`.
- **Khayyum** owns `marking/`, `llm/`, `core/config.py` and `docker-compose.yml`, tunes on the
  **dev** cases only and never opens held-out cases (`cases.jsonl` holds both splits, so only
  `dev.jsonl` is ever handed over).
- **Hazim** labels about 20 cases independently, without AI drafts. His textbook pack is needed
  before any baseline: `content/pack/` on this machine has papers only, so non-exact schemes
  would be marked without the textbook passages the VM sends.

## Technical plan

### One marking configuration, from settings

A frozen `MarkingConfig` (new `marking/config.py`) holds what changes a verdict besides the model
and the content:

| Field | From | Meaning |
|---|---|---|
| `prompt_version` | `LLM_MARKING_PROMPT_VERSION`, default `marking-v1` | selects `marking/prompts/vN.md` as the system instruction |
| `system_instruction` | that file's text | what the model is actually sent |
| `thinking` | `LLM_MARKING_THINKING`, default unset | `minimal`, `low`, `medium` or `high`; unset sends no thinking setting (the model's default) |

`marking_config(settings)` is the **only** way to build one. The worker resolves it once per job
from the global settings; `mark_sub_question` resolves it from its gateway's settings when the
caller passes none; the evaluation runner builds its own `Settings` (model, prompt version,
thinking) and so goes through the same function. No per-call prompt or thinking keywords, no
module-level prompt constant, no monkeypatching, no editing files between runs.

The model stays where it is today: `LLM_MARKING_MODEL`, with `mark_sub_question(model=…)` as the
existing override.

**Validation.** `LLM_MARKING_PROMPT_VERSION` must match `marking-v<N>`; the file must exist, or
`marking_config` raises `ValueError` naming the version; a marking worker checks this at start-up
(`jobs/worker.check_startup`), so a wrong version stops the worker instead of failing every job.
An empty `LLM_MARKING_THINKING` (as
docker-compose passes when unset) means unset; any other value outside the four levels is refused
at start-up by `Settings`.

**Cache identity.** The marking cache key (`marking/cache.marking_key`) takes the config and
includes `prompt_version`, `system_instruction` and `thinking` (key `"thinking"`, `null` when
unset). Adding the field changes every existing key once: answers cached before this change are
marked afresh the next time (a cost of one call each; acceptable before launch). The worker
computes the key from the same config object it passes to the marker.

**Docker Compose.** `LLM_MARKING_PROMPT_VERSION` (default `marking-v1`) and `LLM_MARKING_THINKING`
(default empty) join the shared environment block, so the backend and both workers see the same
values; `.env.template` documents them. Handing over the final configuration is then three
environment values: `LLM_MARKING_MODEL`, `LLM_MARKING_PROMPT_VERSION`, `LLM_MARKING_THINKING`.

### Thinking in the gateway

`LlmGateway.generate(..., thinking_level=None)`: when set, the Vertex request carries
`thinking_config.thinking_level` (`MINIMAL` / `LOW` / `MEDIUM` / `HIGH`); when `None`, no thinking
config is sent, exactly as today. `thinking_budget` is never sent (deprecated on Gemini 3 and
later; sending both is an error). Mock mode ignores it.

A level the model does not support is not replaced by another: Vertex answers HTTP 400, which the
gateway already logs as `vertex_http_400` and raises without retry. A run therefore records the
thinking level **requested**, whether it was **sent** (never in mock mode), and per call whether
the API **accepted** it (a model reply came back, valid or not: `ok` or `invalid_output`) or
**refused** it (`vertex_http_400`); timeouts and server errors are neither.
Neither tells us the reasoning the model actually did; the only related measurement is the output
token count, which includes thought tokens (`thoughts_token_count` is already added to
`output_tokens` in `llm_calls`).

What the official documentation says (Vertex AI "Thinking" page and the Gemini 3.5 model pages,
docs.cloud.google.com, read Dec 6):

| Model | Levels | Default when none is sent | Temperature |
|---|---|---|---|
| `gemini-3.5-flash-lite` | minimal, low, medium, high | minimal | custom values are **ignored** (default 1.0) |
| `gemini-3.5-flash` | minimal, low, medium, high | medium | 0.0–2.0, default 1.0 |

- Thinking cannot be turned fully off on Gemini 3.x. `minimal` is documented as near-off, not
  off; the model may still think on some requests. "Thinking off vs. low" in the schedule becomes
  **minimal vs. low**.
- Today the app sends no thinking setting, so Flash-Lite runs at minimal and Flash at medium. A
  model comparison must therefore pin the same level on both.

**Temperature and repeatability (correction).** The gateway sends `temperature=0` and the spec
promised repeatable marking from it. For the default marking model, `gemini-3.5-flash-lite`, the
model page says custom temperature values are ignored, so temperature 0 does not make its marking
repeatable. The evaluation keeps the repeated baseline (same cases, same configuration, run
twice) to measure how much a result moves between identical runs, and every comparison is read
against that variation. The gateway keeps sending 0: it is honoured by Flash and harmless where
ignored. `docs/spec.md` and `docs/design-notes.md` §7 are corrected to say this.

### Evaluation helpers (`marking/evaluation.py`)

Plain functions the shared runner calls, so it never queries the database or builds prompts
itself (design notes §13). No model calls, no HTTP, no files written.

**Snapshot and provenance**

- `resolve_refs(db, refs) → dict[ref, SchemeRef]` with `SchemeRef(sub_question_id, codes, pairs,
  marks)` for each known ref. Unknown refs are simply absent (the case check reports them).
- `content_fingerprint(db, schemes) → str`: SHA-256 over, for each ref in sorted order, the ref
  and `build_prompt(load_context(db, id, ""))` (local IDs left out, so two databases loaded from
  the same content agree). That text contains everything from
  the content that reaches the model: question, scheme points, notes, approved accepted wordings
  and textbook passages. Two runs with the same fingerprint marked against the same content.
- `MarkingConfig.prompt_sha256`: SHA-256 of the system instruction actually sent.
- `run_provenance(...)` builds the run header described under "Result contract".

**Reading a case file** — `parse_jsonl(text) → (cases, errors)`: errors name line numbers only;
a key repeated inside one object is an error (plain `json.loads` silently keeps the last one, so a
mistyped label could replace another).

**Case check against the loaded snapshot** — `check_cases(cases, schemes, *, allow_held_out=False)
→ list[str]`, run before any model call; any error stops the whole run. Messages name case IDs
and field names only, never answer text. It complements Reece's file-based validator (which
checks his files against the paper JSONs) by checking against the exact database that will be
marked:

- every case has a unique non-empty `id`;
- `input.sub_question_id` (a stable ref, e.g. `mrsm25-1a-ii`, despite the field name) is a known
  ref; `input.answer` is a non-empty string;
- `expected` lists **exactly** the sub-question's point codes (missing and extra codes both
  reported), each `hit`, `close` or `miss`;
- `expected_awarded`, when present, lists exactly the same codes, each a JSON boolean
  (`true`/`false`, not 0/1 or strings);
- `expected_marks`, when present, is a non-negative integer, not above the sub-question's marks;
- `tags`, when present, is a list of strings;
- `split` must be `dev` unless `allow_held_out` (Reece's held-out run). The message for a non-dev
  case names only its ID.

**Scoring** — `score_case(case, scheme, result=None, *, status, error=None, usage=None) →
CaseScore`, one per case: `status` is `ok` (with a `MarkingResult`), `model_failed` (an
`LlmError` code) or `input_error` (the marker refused the input, e.g. a sub-question with no
points). A failed case has no points and no marks; it is never turned into a zero-mark
prediction.

Per point it keeps the human verdict, the model's post-rule verdict and `awarded`, the human
`expected_awarded` (or `None`), and a **derived** award: the app's pairing rule
(`rules.apply_pairing`, `FP_PAIRING_STRICT` as configured) applied to "human verdict is `hit`".
The derived award is a diagnostic only.

**Summary** — `summarise(scores) → Summary`, each figure a `Count(count, total)` so counts and
denominators are always shown with the share:

| Figure | Count / total |
|---|---|
| cases | attempted; `ok`; `model_failed` by error code; `input_error` |
| verdict agreement | points where model verdict = human verdict / points of `ok` cases; plus a 3×3 table (human × model) |
| all verdicts match (`passed` in eval/README) | `ok` cases where every point's verdict matches / `ok` cases |
| **award agreement (headline)** | points where `awarded` = `expected_awarded` / points of `ok` cases **with award labels** |
| too generous | model awarded, human `false` / points the human labelled `false` |
| too strict | model did not award, human `true` / points the human labelled `true` |
| award labels coverage | points with award labels / points of `ok` cases; cases likewise |
| exact total | `ok` cases where `marks_awarded` = `expected_marks` / `ok` cases with `expected_marks` |
| end to end | `ok` cases where every labelled award matches / labelled cases attempted (failures count as not matching here only) |
| derived award (diagnostic) | the same three award figures against the derived award, over every point of `ok` cases, with its own coverage; never the headline and not evidence about pairing or scoring, which it reuses |
| usage | model calls (attempts), retries (= attempts − cases that made a call), input and output tokens, estimated cost (the gateway's list-price estimate), median and maximum latency per case |

Cases without award labels still count towards verdict agreement and the case counts.

**Report** — `report(scores) → dict` with:

- `overall`: every case;
- `security`: cases tagged `security`;
- `known_rule_gap`: cases tagged `known-rule-gap` (scoring rule and scheme intent disagree, so a
  "disagreement" there may be the rule, not the model);
- `model_only`: every case **except** those tagged `security` or `known-rule-gap`, with that
  exclusion written into the report itself;
- `by_tag`: for each tag, its points, award disagreements, too-generous and too-strict counts
  (labelled awards), and verdict disagreements;
- `fairness_pairs`: for each `pair` ID whose members are all `ok`, whether their awards and marks
  are identical; a count of identical pairs over complete pairs, listed pair by pair, with no
  wider claim.

**Paired comparison** — `compare(a, b) → Comparison` between two runs on the same cases: over the
points that are `ok` and award-labelled in both, the counts of right→right, right→wrong,
wrong→right and wrong→wrong, the too-generous count in each run, the same for verdicts, how many
points changed award or verdict at all, and the cases left out with the reason: not marked in
both runs (with each run's status), scheme points differ, or human labels differ. A relabelled
case is never counted as a model change. It reports the differences
as counts; it does not apply a threshold or claim significance. Comparing a configuration with a
repeat of itself gives the run-to-run variation the same way.

### Result contract (for the runner)

Per case, a superset of eval/README's `{id, passed, score, notes}`:

```json
{"id": "m014", "status": "ok", "error": null, "passed": false, "score": 0.67, "award_passed": true,
 "marks_awarded": 0, "expected_marks": 0,
 "points": [{"code": "P2", "expected": "close", "verdict": "hit", "issue": "none", "note": null,
             "expected_awarded": false, "awarded": false, "derived_awarded": false}],
 "usage": {"attempts": 1, "input_tokens": 2810, "output_tokens": 390, "cost_usd": "0.001820",
           "latency_ms": 2140}}
```

A failure: `{"id": "m020", "status": "model_failed", "error": "invalid_output", "passed": false,
"score": null, "points": [], "usage": {"attempts": 2, …}}`.

Run header: run ID, mode (`mock` or `live`), commit and whether the tree had uncommitted changes,
case-file name and SHA-256, the case IDs run, model, prompt version and `prompt_sha256`, thinking
requested and whether it was sent, API acceptance (accepted / refused / calls, as defined
above), temperature sent with the
documented note for the model, endpoint kind (`global` or regional, never the project),
`google-genai` version, `MARKING_LOGIC_VERSION`, `FP_PAIRING_STRICT`, content fingerprint and a
one-line description of the content pack (e.g. "papers only, no textbook" for a wiring check),
and the hypothesis being tested. **Never** the cloud project ID, the database URL or credentials.

**Usage per case** comes from `llm_calls` in the evaluation's own database:
`usage_since(db, after_id)` sums the rows written after the last row ID seen before the case.
This is exact only because the runner marks one case at a time against a database nothing else
writes to; it must not be used against the application database.

## Experiment sequence and budget (after the labels and Hazim's pack)

**Aggregate budget: $3.00, approved by Khayyum on Dec 6** for all dev experiments below
(gateway list-price estimates from `llm_calls`). Steps (N = dev marking cases, expected 20–25):

| Step | What | Calls |
|---|---|---|
| A | Case check against the snapshot; mock run of the harness | 0 paid |
| B | Optional wiring pilot (after approval): 3 cases; may use the papers-only snapshot, labelled "wiring check, not evidence" | 3 |
| C | Baseline: `marking-v1`, current model, thinking pinned to `minimal` | N |
| C′ | The same configuration again (run-to-run variation) | N |
| D | Read every disagreement; class: model, reviewed-content issue, human-label ambiguity, implementation bug | 0 |
| E–F | One justified change as `prompts/v2.md` (`marking-v2`), hypothesis written first; rerun the same cases | N (one more version at most: N) |
| G | Flash vs Flash-Lite, same prompt, same pinned thinking level | N |
| H | `minimal` vs `low` on the chosen model and prompt | N |

About 5N + 3 calls, 6N + 3 with the extra prompt version (≈ 153 for N = 25); each call can make
one retry, so at most twice that.

**Cost estimate** (measured locally on Dec 6 from the 158 text sub-questions of the 5 pack papers,
no model calls; tokens ≈ characters / 4, so treat it as an estimate):

- Input per call: system prompt 2,979 characters + user message mean 1,451 (max 2,738) with a
  300-character answer, papers only. Textbook passages add at most 6,000 characters on non-exact
  schemes (63 % of sub-questions); the response schema adds a little. **≈ 2,400 tokens typical,
  ≈ 3,300 high.**
- Output per call: 2.89 points on average (max 10) at ≈ 75 tokens each, plus thinking tokens
  (billed as output). Thinking is not measured yet: assumed ≤ 200 at `minimal`, ≤ 500 at `low`.
  **≈ 420 tokens typical at minimal, ≈ 950 high.**
- Per call at the gateway's list prices (global endpoint; regional adds 10 %): Flash-Lite minimal
  ≈ $0.0018 (high $0.0034), Flash-Lite low ≈ $0.0025 (high $0.0041), Flash minimal ≈ $0.0074
  (high $0.0135), Flash low ≈ $0.010 (high $0.016).

| Step (N = 25) | Typical | High |
|---|---|---|
| B wiring pilot (3 × Flash-Lite) | $0.01 | $0.01 |
| C, C′, E–F and one extra version (4 × 25 × Flash-Lite minimal) | $0.18 | $0.34 |
| G (25 × Flash minimal) | $0.19 | $0.34 |
| H (25 × the chosen model at low) | $0.06 (Flash-Lite) – $0.25 (Flash) | $0.41 |
| **Total** | **≈ $0.45–0.65** | **≈ $1.10**; every call retried once: ≈ $2.20 |

The approved aggregate budget of **$3.00** covers the high case with every call retried, plus
one repeated Flash run. Per-run `--max-cost`: $0.50 for a Flash-Lite run, $1.00 for a Flash run. The
first live runs replace these estimates with logged tokens; if the logged cost per call is more
than twice the estimate, stop and re-estimate before continuing. Reece's held-out runs are not
in this budget.

- **Retention rule:** keep a prompt change only if labelled award agreement improves and the
  too-generous count does not rise; show the paired counts and the C/C′ variation; call small or
  mixed differences what they are.
- Old prompt files and every run's output are kept. Human labels are never changed to suit the
  model; ambiguous labels go back to the labellers.
- **Two different limits.** The aggregate experiment budget ($3.00, approved) covers all steps.
  Each run also has its own `--max-cost` stop. The stop is checked between cases, after a case's
  calls are logged, so a run can overshoot its limit by at most the case in progress: two
  attempts of one call, about $0.03 at most at list price (Flash, high estimate). The runner adds up each run's logged cost
  against the aggregate budget before starting the next.

## Alternatives considered

- **Prompt version and thinking as keyword arguments of `mark_sub_question`.** Lost: the worker
  would resolve them one way and the runner another, and the cache key could disagree with what
  was sent. One settings-derived config is used by both.
- **Deriving expected awards from hit / close / miss.** Lost as a headline: the app keeps `hit`
  with `misspelled_key_term` and awards nothing, and F + P pairing can withhold a hit fact, so a
  verdict does not imply an award. Kept only as a labelled diagnostic.
- **Reading tokens and retries from `MarkingResult`.** Would change the result type the worker
  stores; the per-attempt `llm_calls` rows already have everything when the database is the
  evaluation's own.
- **A fixed "two points" threshold for a real difference.** Dropped: with ~25 cases it suggests
  certainty it does not have. Raw paired counts plus the repeated-baseline variation are reported
  instead.
- **Sending `thinking_budget=0` for "off".** Not documented for Gemini 3.5 and deprecated there;
  the closest documented setting, `minimal`, is used and named as such.

## Detailed implementation

Local commits on `marking-evaluation` (from `origin/main` c93b9d5), in order:

1. **This plan.**
2. **Gateway thinking level** — `llm/gateway.py`: `ThinkingLevel = Literal["minimal", "low",
   "medium", "high"]`; `generate(..., thinking_level: ThinkingLevel | None = None)` passes it to
   `_generate_vertex`, which sets `thinking_config=types.ThinkingConfig(thinking_level=…)` only
   when given. Tests (`test_llm_gateway.py`, mocked HTTP): the request body carries
   `generationConfig.thinkingConfig.thinkingLevel == "LOW"` when asked, no `thinkingConfig` when
   not, never a `thinkingBudget`; a 400 for an unsupported level is raised as `vertex_http_400`
   after one call.
3. **Marking config** — `core/config.py`: `llm_marking_prompt_version` (pattern
   `^marking-v[1-9][0-9]*$`, default `marking-v1`), `llm_marking_thinking` (`ThinkingLevel |
   None`, empty string → `None`). `marking/config.py`: `MarkingConfig`, `marking_config(settings)`,
   `load_system_instruction(version)` (cached; `ValueError` for a missing file).
   `marking/build_prompt.py`: drop `PROMPT_VERSION` / `SYSTEM_INSTRUCTION`.
   `marking/service.py`: `mark_sub_question(..., config: MarkingConfig | None = None)`; default
   `marking_config(gateway.settings)`; sends `config.system_instruction` and
   `thinking_level=config.thinking`; `MarkingResult` reports `config.prompt_version` (its type is
   unchanged: the runner records the thinking level from the config it built). `marking/cache.py`: `marking_key(context, config, *, …)` with the
   three config fields. `marking/handler.py`: one `config = marking_config(settings)` per job for
   the key and the marker. `docker-compose.yml`, `.env.template`. Tests: the worker and a direct
   call send the same system instruction and thinking level for the same settings; a `marking-v2`
   setting without a file is refused; the key changes with prompt version, prompt text and
   thinking, and not otherwise; `mark_sub_question` still never reads the cache; empty thinking
   means unset; an unknown thinking value is refused.
4. **Evaluation helpers** — `marking/evaluation.py` as above. Tests
   (`test_marking_evaluation.py`, clearly synthetic cases on the demo seed's `demo26-*` refs, mock
   model only): ref resolution without hardcoded IDs; every case-check error (duplicate, unknown
   ref, missing / extra expected point, bad verdict, incomplete or non-boolean
   `expected_awarded`, bad `expected_marks`, non-dev split without its text in the message); a
   hand-calculated two-case example for every summary figure; too-generous vs too-strict
   direction; a failed case stays in the counts and out of the point denominators; the derived
   award differs from the labelled one in the misspelling and pairing cases; the report's
   security / known-rule-gap / model-only groups; paired comparison counts; the content
   fingerprint changes with the scheme and not with the answer; provenance holds no project ID.
5. **Docs** — the temperature and thinking corrections in `docs/spec.md` and
   `docs/design-notes.md` §7.

Each commit passes `ruff` and the backend tests.

## Not in this plan (waits on others)

- **The CLI runner** (`eval/run_eval.py`): case file, output folder, model / prompt version /
  thinking, case selection or pilot limit, dry-run (no gateway, planned calls and worst-case
  cost), mock, and live only with an explicit option; one case at a time; an isolated evaluation
  database built from a fixed content pack. It waits for Reece's answer on whether he has runner
  work; there will be one runner, and he keeps ownership of the independent evaluation.
- **Any paid call** before the runner exists (the budget is approved; the runner, Reece's dev
  cases and, for every step after the wiring pilot, Hazim's pack are not yet available).
- **Any prompt change or model choice**, until Reece's labelled dev cases and Hazim's content pack
  are available.
- **Questions for Reece:** does `expected` describe the app's post-rule verdict (e.g. a correctly
  meant but misspelled key term: `hit` as the app records it, or `close`)? Will he add
  `expected_awarded` (complete, boolean) and, where he judged it, `expected_marks`? Can his
  validator accept a dev-only file? Which content snapshot do his labels assume?
