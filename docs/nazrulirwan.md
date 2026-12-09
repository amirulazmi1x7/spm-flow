# Member document: Reece (nazrulirwan)

## My role

I owned **deployment and CI, evaluation, and security**:

- `.gitlab-ci.yml` (lint, test and deploy jobs) and the deploy setup on the VM,
- the evaluation set and runner in `eval/`, and `docs/evaluation.md`,
- the access-control tests in `backend/tests/security/` and `docs/threat-model.md`.

The README is Amirul's work, not mine, even though the schedule first listed it under my name.

Khayyum built the marking code I evaluated and tuned its prompt. Hazim labelled a sample of my cases
and ran the retrieval evaluation. I scored the marker against my labels, but did not change it.

## What I built

| Date | What | Branch / commit |
|---|---|---|
| Dec 6 | Evaluation cases for the 5 trial papers, with a validator (`eval/validate_cases.py`) and a test wrapper (`backend/tests/test_eval_cases.py`) | `eval/cases` (`0fa9c54`, `6e72e59`, merge `3d05d0a`) |
| Dec 6 | Dev split (tuning only) of the cases | `3b95c83` |
| Dec 7 | CI test job (MySQL service, mocked model), eval test and the deploy job: GitLab OIDC token exchanged by Workload Identity Federation, so no stored secret | `c732cfc`, fix `ac6b712` |
| Dec 7 | `eval/run_eval.py` (calls `mark_sub_question` only, never the database or prompts; isolated eval database) and the access-control security tests | `write/eval-security-tests` (`94e1db4`, merge `3d47616`) |
| Dec 7 | `docs/threat-model.md`: data flow, trust boundaries, threats T-01 to T-21, residual risks | `62d70dc`, `043fc59`, merges on `docs/threat-evaluation` |
| Dec 7 | `docs/evaluation.md`: set, scoring, label agreement, dev baseline, failures, thinking finding, fairness pairs, retrieval results | `043fc59`, `09dabb7`, `f57230f`, `282be88`, `9171660` (merge `46ab340`) |
| Dec 7 | Lint fixes so the pipeline passes | `e3b3bd3` |
| Dec 8 | On the VM: copied the content pack, loaded it, built the retrieval index, and fixed a 502 and a failed sign-in so Hazim could record the demo (no commit; VM only) | — |

What the evaluation contains (numbers from `docs/evaluation.md`):

- **77 cases**: 45 dev, 32 held out. 60 marking cases and 17 Ask cases.
- **5 attack cases** tagged `security` (3 run by the runner) and **6 fairness pairs** (12 cases).
- **Dev baseline**: 26 of 35 marking cases match every point; 117 of 128 points agree (91.4%).
- **Label check**: Hazim independently labelled 20 dev cases. 78 of 83 points agree (94.0%), Cohen's kappa 0.872.
- **Retrieval**: 74% hit (20 of 27) for the textbook search; we kept section chunks because they rank the right page higher.
- **Finding**: with thinking set to `minimal`, `marking-v1` returned invalid replies on two cases. Khayyum's v2 fixed reliability.
- **Held-out run** (one live run, `marking-v2` with thinking `minimal`, the frozen configuration): 20 of 25 marking cases match every point; 93 of 98 points agree (94.9%). The held-out attack case passes, and both held-out fairness pairs give identical outcomes for both members. The run cost $0.035. The five failing points are listed in `docs/evaluation.md` (section 6). It is one run, so it is not a before-and-after comparison with the dev baseline.

What is not done: Ask answers are not scored, and the SAST findings list is not in the repository. I need GitLab access to the security report to add it to the threat model.

### Main design choices

- **The evaluation calls the marking function directly, with the cache skipped,** so every case measures the model and not a cached answer.
- **Verdict and award are reported separately.** A misspelled key term can be a correct `hit` but earn no mark.
- **Known rule gaps are reported apart from model error** (6 cases where the scoring rule and the scheme's intent disagree).
- **Failures stay in the results.** An attack that got through would be reported, not removed.
- **Deploy uses no stored secret.** CI gets a short-lived token; the VM keeps its own `.env`; deploys never remove volumes.

## AI sessions I used

All with Claude Code in the repository. Session IDs come from my `ai_log:` commits (125 log files).

| Date | Session | What it was for |
|---|---|---|
| Dec 4 | `ef97519f` | Explore the codebase and find my tasks in the schedule |
| Dec 4 – 6 | `8d4ea782` | Plan and write the evaluation cases, dev/test split, fairness pairs and security cases; syncing with `main`; lint fixes |
| Dec 6 – 7 | `4b7dd2b1` | Plan deployment, CI and security; step-by-step GCP setup (Workload Identity, service account, VM, static IP); MR summary |
| Dec 7 | `50ab5dc5` | Write `run_eval.py` and the security tests |
| Dec 7 | `755087e6`, `36ee96ad` | List my remaining tasks; plan and implement the first steps of `evaluation.md` |
| Dec 7 | `8f425052` | Fix a service-account problem on the VM |
| Dec 7 | `1a2cdf5b` | Read teammates' requests; plan and draft `evaluation.md` and `threat-model.md`; settle open gaps; update counts; CI lint fix |
| Dec 7 | `070cb8a7` | Finish `evaluation.md`: retrieval results, dev run, thinking finding (sections 5 to 7) |
| Dec 8 | `089c5b73` | Answer Hazim's request: demo password, copy and load the content pack on the VM, index retrieval, fix 502 and sign-in |

## How I checked the AI's work

- **Ran checks before pushing.** I ran `ruff` and the full test suite, including the validator wrapper, before pushing. I fixed the issues they surfaced in commits `6e72e59` and `e3b3bd3`. When CI failed, I brought the actual pipeline logs into the session, traced the errors, and fixed them in `ac6b712`.

- **Verified evaluation cases against the original sources.** I checked that every sub-question reference and chunk key existed and that the development and test sets did not overlap. I also independently labelled the marking cases using the original papers and mark schemes rather than relying on AI-generated labels.

- **Had a second person independently review the labels.** Hazim labelled 20 cases without seeing my annotations. I documented the disagreements in `docs/evaluation.md` and revised `m022` to follow the agreed misspelling convention.

- **Cross-checked AI-generated claims against teammates' results.** I recorded Khayyum's runs and Hazim's retrieval results alongside their sources. I distinguished verified repository results from unverified claims, and I reported the held-out score only after the run wrote it to `eval/results-test.json`.

- **Maintained control over Git operations.** Before every push, I checked whether the changes were safe to commit, reviewed `git status` for unexpected or untracked files, and personally handled the commits and pushes.

- **Verified the deployment on the VM.** I checked `docker compose ps`, tested `/api/health`, confirmed the number of loaded content rows, and compared the content-pack fingerprint to verify that the expected content was deployed.

- **Made key evaluation decisions myself.** I decided on the misspelling convention and determined which cases should count as known rule gaps instead of allowing the AI to make those judgement calls.

- **Identified and corrected AI-generated inaccuracies.** AI-generated evaluation claims were not always supported by the available evidence. For example, I caught claims implying that evaluation results, such as the held-out score, had been verified when the repository contained no corresponding results. I removed those unsupported claims and retained only findings that could be traced to actual runs, source files, or teammate-provided evidence.
