# Dev evaluation runs (marking): Dec 7

Dev split only (`eval/dev.jsonl`). No held-out case was opened or run. Labels were not changed.
Run by Khayyum, with Vertex AI, against an isolated SQLite evaluation database built from the
verified combined content pack. The application database was never used.

## Fixed inputs

| | |
|---|---|
| Code | `origin/main` `c12ca6a` (baseline); prompt `v2` added on this branch |
| Cases | `eval/dev.jsonl`, sha256 `5eb69c61104c2a06f465999ce4f940ce4a2ec8ecc6bd83b078602a6fcf42ce1c`: 35 marking cases, 10 Ask cases (not run by the runner) |
| Content pack | `925d23b993d8acbd61806e63d6ad6289bf413429e2c9b9c96b1fccad1097f081` (771 files), matches `docs/content-pack-snapshot.json` |
| Content fingerprint (DB, the 35 cases' schemes) | `37a15317d9462658ded633da8f6431553adc16480479122818106283a9705333` |
| Model | `gemini-3.5-flash-lite`, global endpoint (temperature 0 is sent; this model ignores it) |
| Thinking | `minimal` (accepted by Vertex on every call: 0 refused) |
| Prompt v1 | `marking-v1`, sha256 `8c88ab2fcbd77741994d919ebd967a3b42fac53292f38ec4b12089010b4f06cc` |
| Prompt v2 | `marking-v2`, sha256 `d2e77fd2f473fad83ae1247de5f5f0d6c1b773b5b949d73e559fae2f505e892d` |

## Baseline: marking-v1

Output: [`2026-12-07-v1-baseline.json`](2026-12-07-v1-baseline.json).

- **Cases:** 25 / 35 passed (every point's verdict matches the human label). 33 returned a reply;
  2 failed after the gateway's retry (`invalid_output`: m003, m011).
- **Verdict agreement** (points, the 33 cases with a reply): 111 / 120 (92.5 %).
- **Award accuracy** (human `expected_awarded` labels exist for **5 cases, 16 points only**):
  13 / 16 points agree; 3 too generous, 0 too strict; 3 / 5 cases right end to end; exact total
  marks 4 / 5. Too small a sample to support a headline claim.
- **Fairness pairs:** 4 / 4 identical (polished vs second-language English).
- **Security cases:** 2 / 2 handled as labelled.
- **Cost:** 37 calls (35 + 2 retries), 86,082 input and 10,481 output tokens, **$0.052** at the
  gateway's list prices. Median latency 1.4 s.

### Every failed case

| Case | Ref | What happened | Class |
|---|---|---|---|
| m003 | keda25-2c-ii | Invalid reply twice: P1 judged `close` with issue `rejected_wording`, which the reply schema allows only with `miss` (reproduced in 4 of 4 diagnostic calls). | **Model error caused by an ambiguous prompt**: rule 6 said a rejected wording "can never make a point a hit" but not what it is instead. The validator was right to refuse. |
| m011 | keda25-6b-i | Same as m003 (3 of 4 diagnostic calls). | Same: model error from an ambiguous prompt rule |
| m006 | mrsm25-6d | P1 `close` / `missing_qualifier`; human `miss` (one side of the comparison uses a wording the examiner note rejects). No mark difference. | Model error, same family (a rejected wording judged as partly right) |
| m013 | mrsm25-1a-ii | Two features listed ("Explain one adaptive feature") without explanations; model hits P1 and P6 → 2 marks; human: all miss. | **Reviewed-content issue / known rule gap** (tagged `known-rule-gap`): the scheme is stored as "any 2" over P1–P7, so code can't require one feature with its own explanation. Not fixable by the prompt alone. |
| m018 | mrsm25-4c | P3: "respire without oxygen and make alcohol" judged `close`; human `hit` (alcoholic fermentation). No mark difference (cap of 2). | Model error (too strict) |
| m020 | mrsm25-2c | "Polr head": model `hit` + `misspelled_key_term` (code then awards nothing); human verdict `miss`. Award labels agree (P1 not awarded, 1 mark). | **Reference-label convention**: the app records a misspelled key term as hit + `misspelled_key_term` and never awards it; the label records `miss`. Same outcome; only the verdict convention differs. |
| m025 | kl26-5a-ii | P2 ("convert glycogen to glucose") judged `close`/`loose_wording`; human `hit` → **0 marks instead of 2** (F2 needs its explanation). | Model error (too strict). The stored point text keeps the scheme's grammar slip ("Convert glycogen is to glucose"), which may contribute. |
| m026 | kl26-1b-i | P2 ("reduces water loss through its leaves") judged `miss`; human `hit`. Award labels agree (all not awarded, because the human expects the explanation to need its fact). | Model error on the verdict (too strict); separately a **known rule gap**: with `FP_PAIRING_STRICT = False` the app would have awarded P2 on a hit, while the human award label says no. |
| m052, m053 | kl26-2b | P2 ("cholesterol increases in the form of LDL") judged `miss` in both; human `hit`. Both answers only name "LDL cholesterol" when describing the deposit (P3). No mark difference (cap of 2); the fairness pair is identical. | **Reference-label ambiguity**: whether naming LDL in P3's context also states P2 is debatable. Left to the labellers; the label was not changed. |

No implementation error was found: the validator, scoring rules and runner did what they
should on every case.

### Diagnostic calls (outside the runs)

To see *why* m003 and m011 failed (the gateway records only `invalid_output`, not the reply), 10
single calls were made with the same prompt, model and thinking level, outside the runner:
**$0.0161** in total. 7 of 8 repeat calls reproduced `close` + `rejected_wording`.

## Change: marking-v2 (one change, written before the rerun)

**Hypothesis.** Rule 6 tells the model only what a rejected wording can't be (a hit). The model then
often picks `close` with issue `rejected_wording`, a combination the reply schema refuses, so the
answer fails after two calls. Saying explicitly that a rejected wording makes the point a `miss`
with `rejected_wording` (never `hit` or `close`) should remove those invalid replies (m003, m011)
and may also turn m006's P1 into the labelled `miss`. Nothing else in the prompt changes; model and
thinking level stay the same.

**Retention rule** (docs/plans/marking-evaluation.md): keep v2 only if verdict agreement does not
fall, invalid replies drop, and the too-generous award count does not rise. Small or mixed
differences are reported as such.
