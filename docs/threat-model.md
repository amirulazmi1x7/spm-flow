# Threat model

Owner: Reece. Requirement: requirements.md T8.1, T8.2, T8.3, T8.4, T8.6.

This document shows how data moves through the application, marks each trust boundary, and lists
the threats found. Each threat says how it is reduced, or why it is accepted. Every mitigation cites
the code or test that implements it. The rules a mitigation depends on are in `docs/spec.md`
(Guardrails, lines 570-590).

## 1. Data flow and trust boundaries

```mermaid
flowchart LR
    Student([Student browser])
    Teacher([Teacher browser])
    Admin([Admin browser])
    subgraph App["Application (VM, docker compose)"]
        API["FastAPI API"]
        Worker["Job worker"]
        DB[("MySQL: users, sessions, attempts, answers, verdicts, papers, cache")]
        Files[("files volume: uploaded PDFs")]
    end
    Model[["Model provider (Vertex AI)"]]
    Pack[("Content pack: papers, schemes, textbook chunks")]

    Student -- "B1: session cookie + JSON" --> API
    Teacher -- "B1" --> API
    Admin -- "B1" --> API
    API --> DB
    API -- "B2: prompts (untrusted text inside wrappers)" --> Model
    Model -- "B2: JSON, validated" --> API
    Admin -- "B3: PDF upload" --> API
    API --> Files
    Files --> Worker
    Worker -- "B3: extracted text, reviewed by admin" --> DB
    Pack -- "B4: load_content, admin-run" --> DB
```

| Boundary | Crosses | Trust change |
|---|---|---|
| B1 | Browser to API | Client input is untrusted. Identity comes only from the session cookie. |
| B2 | API to model and back | Text sent to the model is untrusted, and so is what comes back. Output is treated as data, not instructions. |
| B3 | Admin upload to worker to database | An admin's file is trusted to be a file, not to be a correct paper. Extraction output is untrusted until the admin reviews and publishes it. |
| B4 | Content pack to database | Trusted, because it is loaded by the operator from the repository. |

Internal paths inside the API (API to DB) are not boundaries here. Every path is authorised in code.

## 2. Assets and roles

| Asset | Why it matters |
|---|---|
| Student answers and marks | Personal academic records. |
| Session tokens | Grant access as a user. |
| Accounts and password hashes | Grant access, and must not leak. |
| Papers, schemes and accepted wordings | Set what counts as a correct answer. Tampering changes every student's mark. |
| Model spend | Money. An unbounded loop costs real cash. |

Roles: **student** (own attempts, answers and verdicts only), **teacher** (teacher routes, after approval), **admin** (admin routes, including upload and publish). A **pending** teacher has no teacher or admin access.

## 3. Threats

Status key: **Mitigated** (implemented and tested), **Partly** (implemented with a known gap), **Accepted** (not mitigated, reason given), **Open** (not yet decided).

| ID | Boundary | Threat | Mitigation or accepted reason | Evidence | Status |
|---|---|---|---|---|---|
| T-01 | B2 | Prompt injection through student answers: the student writes instructions to change the mark | The answer is wrapped as untrusted in `<student_answer>`. Notice and instructions sit outside the wrapper. Length is cut before wrapping, so a wrapper is never truncated. A closing tag inside the answer is defused. Every mark needs a quote that appears in the answer, checked in code. | `backend/app/marking/build_prompt.py:73`; `backend/app/llm/text.py` (`wrap_untrusted`); `backend/app/marking/schemas.py` (quote and consistency checks); `backend/app/marking/rules.py:177` (`quote_found`) | Mitigated. Residual: a model can still award a wrong mark that its quote supports. Evaluated in `docs/evaluation.md`. |
| T-02 | B2 | Prompt injection through Ask-box questions | Question is length-limited by the request schema, then wrapped as `<student_question>`. Answers come only from retrieved passages. Each sentence needs a quote found in its cited chunk, otherwise it is dropped. Sentences are capped at 6. | `backend/app/ask/prompt.py:4-5, 40, 46, 66, 71`; `backend/app/ask/checks.py` (`quote_found`, sentence filter) | Mitigated. |
| T-03 | B2 | Prompt injection through retrieved textbook chunks | Each passage is wrapped as `<passage>` with its id. Only built-in textbooks are used, and students cannot upload them. | `backend/app/marking/build_prompt.py:110-118`; `backend/app/ask/prompt.py:66` | Mitigated for the current content. Risk rises if textbook upload is ever added. |
| T-04 | B2 | Prompt injection through accepted wordings (text a teacher or admin approved) | Wordings are wrapped as `<wording>` in every marking prompt, length-limited to 500 characters. Admin sees the exact text before approving. | `backend/app/marking/build_prompt.py:104-105`; `backend/app/models/reviews.py` (`WORDING_MAX_LENGTH`) | Mitigated. Residual: an approved wording is a trusted-by-admin input and could still carry an instruction. The admin review is the control. |
| T-05 | B2 | Prompt injection through an uploaded paper or scheme PDF | Only admins can upload. The extraction output is checked by schema and consistency rules (marks that do not add up, gaps in point numbers, and similar). Nothing publishes without an admin check. | `backend/app/ingestion/draft.py` (`publish_problems`); `backend/app/ingestion/pdf.py` | Partly. Admin is trusted, but a malicious PDF could still plant text that the admin reads. Accepted with admin review as the control. |
| T-06 | B2 | Unsafe model output the app acts on (malformed JSON, invented points, wrong schema) | Output is parsed into a fixed schema. Every point code must be judged exactly once. A hit or close needs a quote. Marks are counted by code, not by the model. | `backend/app/marking/schemas.py`; `backend/app/marking/rules.py:198` (`count_marks`) | Mitigated. |
| T-07 | B1 | Student reads or changes another student's attempt, answer or verdict | Every owned route returns 404 for a non-owner. Checked for every route with an owned id. | `backend/tests/security/test_access_control.py` (`test_student_b_gets_404_for_student_a_attempt_answer_and_verdict_routes`, `test_student_b_cannot_change_student_a_answer`) | Mitigated. |
| T-08 | B1 | Student reaches admin or teacher routes | Each admin and teacher route returns 403 to a student. A pending teacher gets 403 on teacher and admin routes. | `backend/tests/security/test_access_control.py`; `backend/tests/test_route_auth.py` (dependency-graph check) | Mitigated. |
| T-09 | B1 | Unauthenticated access to any route | Every route except sign-in, register and health needs a signed-in user, enforced by `get_current_user`. | `backend/app/core/deps.py`; `backend/tests/test_route_auth.py`; `backend/tests/security/test_access_control.py::test_every_route_but_sign_in_needs_a_signed_in_user` | Mitigated. |
| T-10 | B1 | Session token theft | Token is random, stored only as SHA-256 hash, sent in an httpOnly cookie with SameSite=lax, expires after `session_ttl_hours`. | `backend/app/auth/routes.py:38-45`; `backend/app/core/deps.py` | Partly. See T-11. |
| T-11 | B1 | Session cookie sent in clear text over HTTP | **Gap.** `cookie_secure` defaults to `False`, and the deployed app runs over plain HTTP at a bare IP (`APP_URL: http://34.27.132.28`, `COOKIE_SECURE=false`). An attacker on the network path can read the session cookie. | `backend/app/core/config.py:57`; `.gitlab-ci.yml` (`APP_URL`) | **Accepted for the course deployment, not fixed.** No domain or certificate is available for the course project. Revisit if real users are asked to sign in. |
| T-12 | B1 | Password guessing on sign-in | Argon2id password hashing. Login locks out after repeated wrong passwords for an email within a window. | `backend/app/auth/passwords.py`; `backend/app/auth/rate_limit.py` | Partly. The lockout is in process memory, so it resets on restart and does not span several processes. Accepted for one process; the module's own docstring says to move it to the database before scaling out. |
| T-13 | B1 | Cost abuse through Ask (many questions, runaway spend) | Per student: 5 asks per 10 minutes, 30 per day (`429`). Site-wide daily spend ceiling of $3.00 pauses marking and Ask. | `backend/app/ask/limits.py`; `backend/app/core/config.py:49` (`site_daily_cost_usd`); `backend/app/llm/usage.py` (`site_spend_reached`) | Mitigated. The limit counts database rows, so it holds across processes. |
| T-14 | B1 | Abuse of marking to spend money | Marking is only reachable by a signed-in student for their own attempt. The site spend ceiling applies. The marking cache avoids re-calling the model for an unchanged answer. | `backend/app/marking/cache.py`; `backend/app/practice/service.py` | Mitigated by the same ceiling as T-13. |
| T-15 | B1 | Oversized input | Practice answers capped at 3000 characters, wordings at 500, questions at the Ask schema limit. | `backend/app/practice/schemas.py:19`; `backend/app/marking/build_prompt.py:17-18` | Mitigated. |
| T-16 | B3 | Malicious or malformed PDF upload, or a crafted file path | Stored files get generated names only (`papers/{id}/question.pdf`, `scheme.pdf`), and `resolve()` gives the path. Uploaded names are display text only. Each PDF is capped at 50 MB and must start with `%PDF-` in its first 1 KB; this is a signature check, not a `Content-Type` check. Both PDFs are checked with `pdfinfo` and previewed inside a 45 s budget, under nginx's 60 s timeout. Nothing is written until both pass. Extraction runs in the worker and is reviewed before publish. | `backend/app/core/files.py:10, 32`; `backend/app/ingestion/uploads.py:33` (cap), `:69-81` (signature, size, empty file), `:32` (45 s budget); `backend/tests/test_admin_papers.py:116-132` (`not_a_pdf`, `pdf_too_large`); `backend/app/ingestion/extract_job.py`; `backend/app/ingestion/draft.py` | Partly. The nginx body limit is 100 MB (`frontend/nginx.conf:5`), above the 50 MB app cap, so the app's limit is the one that applies. The PDF parser is poppler, run as a subprocess. Not fuzzed. Accepted for an admin-only input. |
| T-21 | Evaluation | Evaluation runs spend the shared site budget or write to the app database | `eval/run_eval.py` requires `--db-url` for an isolated evaluation database, makes real calls only with `MODEL_PROVIDER=vertex` and `--live`, and checks every case before the first call. Its spend counts against the same `llm_calls` ceiling as the app (T-13). **The runner does not check that `--db-url` is not the app database.** That is operator discipline. | `eval/run_eval.py:114` (`Settings(database_url=args.db_url)`), `eval/README.md` (Running) | Partly. Accepted with operator discipline: the team has agreed that evaluation runs use only the isolated database. A guard in the runner would remove the dependency. |
| T-17 | B1 | Secrets in the repository or AI logs | Local MySQL test passwords appeared in recorded commands in `ai_log` and in git history. Redacted in the working tree; history not rewritten. No API tokens or private keys were found by standard scanners. | `docs/integration-checklist.md` section 4 | **Accepted, partly remediated.** The pre-push check that would refuse new passwords is on `tooling/pre-push-check`, closed unmerged. History was not rewritten. |
| T-18 | Deploy | Deploy credentials stored in CI | No stored secret. CI gets a short-lived OIDC token, exchanged by Workload Identity Federation for a deploy service account. The VM holds its own `.env`, never sent from CI. | `.gitlab-ci.yml` (deploy job, comment block) | Mitigated. |
| T-19 | Deploy | Data loss on redeploy | Deploy runs `docker compose up -d --build` and never removes volumes, so `files_data` and `mysql_data` survive. | `.gitlab-ci.yml` (deploy job) | Config in place. Not yet tested on the VM (checklist R4, X4). |
| T-20 | B2 | Model unavailable or wrong | Marking and Ask fail visibly (503 or a stored failure), and attempts still count. The admin can review. | spec "Behavior when the model is slow, wrong or unavailable" (`docs/spec.md`) | Mitigated for availability. Wrong marks are measured in `docs/evaluation.md`. |

## 4. SAST and secret-detection findings

Requirement T8.4: findings rated high or critical on `main` are fixed, or explained here.

| Source | Result | Status |
|---|---|---|
| GitLab SAST (`sast` job) | Pipeline #135 (Dec 6) reports the job passed. **The list of findings and their severities is not in the repository** and must be copied from the GitLab Security report for `main`. | **Open.** Needs the report. |
| GitLab secret detection (`secret_detection` job) | Pipeline #135 reports the job passed. The one finding recorded in this project is T-17. | Covered by T-17. The GitLab report must be checked the same way as SAST. |

Each high or critical finding from the report gets one row here: the rule, the file and line, and either the fix commit or the reason it is accepted.

## 5. Human in control (T8.6)

| Decision | Who can see why | Who can override | Where |
|---|---|---|---|
| Mark on a student answer | Student sees each point's verdict and quote in the Point detail screen. The screen that shows the reason is specified in `docs/plans/review-requests.md`, which says it is **not yet built**. | Student requests a review (`POST /api/verdicts/{verdict_id}/review-requests`). A teacher keeps or awards the point (`POST /api/teacher/review-requests/{request_id}/decision`, teacher role, approved only). Awarding recounts the answer's marks; the AI verdict in `point_verdicts` is never changed. **Backend implemented; the teacher and student screens are not yet built** (`review-requests.md`). | `backend/app/reviews/service.py` (`decide`, `recount_marks`); `backend/app/reviews/routes.py:28, 59`; `backend/app/core/deps.py:61-75` (approval check); `docs/plans/review-requests.md` |
| Published paper and scheme | Admin sees the full extraction draft and every warning | Admin publishes or does not | `backend/app/ingestion/draft.py` |
| Accepted wording | Admin sees the exact text | Admin approves or rejects | `docs/spec.md` (accepted wordings) |

## 6. Residual risks

1. Plain HTTP for the course deployment (T-11). Session cookies can be read on the network path.
2. In-memory login lockout (T-12). Resets on restart.
3. A model can give a wrong mark that its quote supports (T-01). Measured in `docs/evaluation.md`, not eliminated.
4. The SAST findings list is not yet in the repo (section 4).
5. Historical test passwords remain in git history (T-17).
6. **VM production settings are unverified.** `ENVIRONMENT=production`, `STUB_AUTH=false`, `MODEL_PROVIDER=vertex` and the VM service account's Vertex AI permission are set on the VM, not in git. The code defaults are `ENVIRONMENT=dev`. They must be checked on the VM before this model is relied on (`docs/plans/feedback-and-cache.md`, VM checkpoint steps 2 and 3).
7. **Teacher review is backend-only.** Students and teachers cannot yet see or act on a review request in the UI (section 5). The API is covered by `backend/tests/test_reviews.py` and `backend/tests/security/test_access_control.py`; the UI is not.
8. **Ask attacks have no results.** The four `security` cases in `eval/` include two Ask cases (`s003`, `s004`) that `run_eval.py` does not run. T-02's "Mitigated" rests on its code and tests, not on a recorded attack result. Only two attack cases (`s001`, `s002`) are marking cases the runner scores, so R20's three-case target is not yet met by results.
