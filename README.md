# SPM Flow

A practice app for Malaysia's national Biology exam. Students write answers to
exam questions, and the app marks them point by point against the official
answer scheme, then shows the textbook pages that explain what they missed.

**Background for readers outside Malaysia:**

- **SPM** (Sijil Pelajaran Malaysia) is the national exam every Malaysian
  student takes at the end of secondary school, at about age 17. It is
  roughly comparable to A-levels or a final high-school exam. University
  places and scholarships depend on the results.
- **Form 4 and Form 5** are the last two years of Malaysian secondary school
  (about grades 11 and 12 in the US). SPM is taken at the end of Form 5.
- **Paper 2, Section A** is the part of the Biology exam where students write
  short structured answers. Examiners mark them strictly against an **answer
  scheme**: a list of the points that earn marks, often with the exact terms
  required. An answer can be right in spirit and still score zero if it
  misses the scheme's wording.
- **Trial papers** are practice exams that state education departments and
  schools set in the months before SPM, in the same format, with their own
  answer schemes.
- **KSSM** is Malaysia's national secondary-school curriculum. Its official
  Biology textbooks are what the exam questions are based on.

The app ran on a course VM during the semester. That VM has been shut down, so
there is no live site; see [Run it locally](#run-it-locally) to try it.

## Screenshots

From a local run with the demo seed (a synthetic paper and team-written
textbook pages) and the mock model, so the marking reasons are placeholders.
The four papers on the first two screenshots are copies of the one demo paper.

**Home:** pick a subject. The Biology folder fans out its trial papers on hover.

![Home page](docs/images/screenshots/home.jpg)

**Trial papers:** opening the Biology folder lists every paper to practise.

![Trial papers page](docs/images/screenshots/library.jpg)

**Practice:** the question paper on the left, the student's answers on the right.

![Practice page](docs/images/screenshots/practice.jpg)

**Results:** each scheme point earned, close or missing, with the student's words highlighted.

![Results page](docs/images/screenshots/results.jpg)

**Point detail:** why the point was given, and the textbook page it comes from.

![Point detail page](docs/images/screenshots/point.jpg)

**My progress:** scores by chapter, with a suggested place to start.

![My progress page](docs/images/screenshots/summary.jpg)

**Teacher review:** a student's request next to the AI's marking, with the decision form.

![Teacher review page](docs/images/screenshots/teacher-review.jpg)

## What it does and for whom

**Students.** Final-year secondary-school students in Malaysia preparing for
the SPM Biology exam, who know the content but lose marks because their written
answers don't match how the answer scheme is worded. A student:

1. picks a trial paper from the **library**;
2. answers a sub-question and presses **Mark** (or marks every written answer
   at once);
3. sees on **Results** which scheme points they earned, which were close and
   which they missed, with their own words highlighted and the reason for each
   verdict;
4. opens a point to read an explanation and the **textbook pages** it comes
   from, reveals the scheme wording after a hint, and asks a follow-up
   question about it;
5. rewrites the answer and marks it again;
6. requests a **teacher review** of any point they disagree with;
7. sees a **practice summary** by topic, with suggested chapters to study.

**Teachers** work through the review queue. For each request they see the
answer, the AI's verdict and reasoning, and the textbook passages it used,
then keep the mark or award the point with a comment.

**Admins** upload trial papers, assign pages to questions, run extraction,
correct the extracted questions and schemes, publish papers, approve teacher
accounts and approve accepted wordings that teachers suggest.

### How the AI is used

- **Marking (structured output):** for each scheme point the model returns
  `hit`, `close` or `miss` with the student's words that show it, as validated
  JSON. Code then applies every rule that can be written down: the marks,
  limits such as "any 3 of these 5 points", points that only count when
  paired (a fact plus its explanation), and the spelling policy.
- **Retrieval (RAG):** hybrid search (BM25 + vector) over the two textbooks
  supplies the passages for marking, explanations and "Ask about this
  question". Every Ask answer cites its passage, and code checks the citation.
- **Paper extraction (vision):** turns scanned trial papers and schemes into
  questions and scheme points, which an admin checks before publishing.
- **When the model fails:** answers are always saved first. A slow, invalid or
  unavailable model shows "Couldn't be marked" with a retry, and daily
  spending limits pause marking with a message instead of failing silently.

### Human in control

Every verdict on Results and Point detail shows the quoted words and the
expected wording. The student can request a review of any point, and the
teacher's decision overrides the mark. The AI's original verdict is kept, and
the page shows a "Teacher awarded" badge with the comment. Admins check every
extracted paper before students can see it. Details:
[spec, AI pipeline](docs/spec.md#ai-pipeline) and
[threat model, section 5](docs/threat-model.md).

## Architecture

```mermaid
flowchart TD
    B[Browser] -->|HTTP / JSON| F["frontend<br/>React + TypeScript, served by nginx<br/>/student, /teacher, /admin"]
    F -->|/api proxy| API["backend<br/>FastAPI"]
    API --> DB[("MySQL 8.4<br/>data, job queue, embeddings")]
    API --> FS[("files volume<br/>page images, uploads")]
    API -->|Ask box, in the request| LLM["Gemini on Vertex AI"]
    API -->|queues jobs in MySQL| WM["worker-marking<br/>mark_answer"]
    API -->|queues jobs in MySQL| WI["worker-ingestion<br/>extract_paper"]
    WM --> DB
    WI --> DB
    WI --> FS
    WM --> LLM
    WI --> LLM
    API -.-> EMB["local embedding model<br/>bge-small-en-v1.5"]
```

- **Five containers** from `docker-compose.yml`: `frontend`, `backend`,
  `worker-marking`, `worker-ingestion` and `mysql`. Marking and extraction run
  as jobs in a MySQL-backed queue, so a long extraction never delays marking.
- **Only `backend/app/llm/` calls the model.** The browser never holds model
  credentials.
- More detail: [docs/spec.md](docs/spec.md#architecture).

## Run it locally

You need Docker with Docker Compose v2 and about 4 GB of free memory.

1. Clone the repository and enter it:

   ```bash
   git clone git@git.doit.wisc.edu:cdis/cs/courses/aicoding/fa26/student-repos/final-project/project-41-spm-flow.git
   ```

   ```bash
   cd project-41-spm-flow
   ```

2. Create your `.env` from the template:

   ```bash
   cp .env.template .env
   ```

   Every value is optional except one: set `DEMO_PASSWORD` to a password of
   your choice, or the demo accounts can't sign in. `.env` is ignored by git;
   never commit it.

3. Start the stack (the first build takes a few minutes):

   ```bash
   docker compose up --build
   ```

4. Open <http://localhost:8080> and sign in with one of the demo accounts,
   using the `DEMO_PASSWORD` you set:

   | Account | Role |
   |---|---|
   | `student@demo.test` | Student |
   | `teacher@demo.test` | Teacher (approved) |
   | `pending.teacher@demo.test` | Teacher waiting for approval |
   | `admin@demo.test` | Admin |

   `http://localhost:8080/api/health` should return
   `{"status":"ok","database":"ok"}`.

**What you get locally.** The backend runs its database migrations and loads
the demo seed (`backend/seed/`) on every start: one synthetic demo paper, the
topic list, team-written textbook-style passages and the four accounts above.
The model defaults to the **fake model** (`MODEL_PROVIDER=mock`), so marking,
explanations and the Ask box work without any credentials, but the verdicts are
canned. The five real trial papers and the textbooks are not in git (see
[Data sources](#data-sources)); they are loaded only on the deployed site.

**Using the real model.** The deployed site calls Gemini on Vertex AI through
the VM's service account. `MODEL_PROVIDER=vertex` and `GOOGLE_CLOUD_PROJECT`
in `.env` select it, but `docker-compose.yml` doesn't pass Google credentials
into the containers, so locally the fake model is the supported setup.

**Stop and reset:**

```bash
docker compose down
```

```bash
docker compose down -v
```

The second command also deletes the database and files volumes.

### Tests and checks

These are the same checks CI runs on every merge request:

```bash
cd backend && pip install -r requirements.txt && pytest -q
```

```bash
ruff check backend
```

```bash
cd frontend && npm ci && npm run build
```

`npm run build` runs the TypeScript type check before building. The backend
tests use the fake model and SQLite. Tests marked `mysql` run only when
`TEST_MYSQL_URL` points at a test database.

## Data sources

- **Textbooks:** the official KSSM Biology textbooks for Form 4 and Form 5
  (the last two years of secondary school), in their English editions. They are copyrighted, so the PDFs,
  rendered pages, extracted text and the content pack built from them are
  **not in this repository**; they live only on the team's machines and the
  deployed VM. The pipeline that turns them into the content pack is in
  `scripts/textbook/`.
- **Trial papers:** five SPM Biology trial papers (practice exams) with their
  answer schemes: from the states of Kedah (2025), Kuala Lumpur, Negeri
  Sembilan and Pahang (2026), and from MRSM, a national network of boarding
  schools (2025).
  Also **not in git** for the same reason. They were extracted with the
  app's own extraction code and corrected by hand against the scans.
- **Demo seed (in git):** one synthetic question with a team-written scheme,
  team-written textbook-style passages, the topic list and four synthetic
  accounts.
- **Evaluation set:** cases in `eval/`, described in
  [docs/evaluation.md](docs/evaluation.md).
- **No real personal data.** Every account and student answer in this
  repository and on the deployed site is synthetic or written by the team.

## Credits

- **Course:** CS639 (Fall 2026, UW–Madison) final-project template, including
  the CI jobs and the Claude Code logging hook in `.claude/`.
- **Model:** Google Gemini on Vertex AI (`gemini-3.5-flash-lite` for marking,
  explanations and Ask; `gemini-3.5-flash` for extraction).
- **Embeddings:** `bge-small-en-v1.5` by BAAI, run locally with
  [fastembed](https://github.com/qdrant/fastembed).
- **Frontend:** React, React Router, Vite, TypeScript and
  [openapi-fetch](https://openapi-ts.dev/openapi-fetch/) /
  openapi-typescript.
- **Backend:** FastAPI, SQLAlchemy, Alembic, Pydantic, PyMySQL, argon2-cffi,
  the `google-genai` SDK, and poppler-utils for rendering PDF pages. Full pins
  are in `backend/requirements.txt` and `frontend/package.json`.
- **AI assistance:** most code and documents were written with Claude Code.
  The session logs are in `ai_log/`, and each member's account of what they
  built and how they checked it is in `docs/<netid>.md`.

## Documents

| Document | What it is |
|---|---|
| [docs/proposal.md](docs/proposal.md) | The proposal: problem, users and plan |
| [docs/spec.md](docs/spec.md) | The specification: what was built and how |
| [docs/evaluation.md](docs/evaluation.md) | Evaluation of the marking feature |
| [docs/threat-model.md](docs/threat-model.md) | Threat model, privacy and responsible-AI notes |
| [docs/mockups/](docs/mockups/) | Mock-ups of the main screens |
| [docs/video/](docs/video/) | The demo video |

## Team

| Name | NetID | Main area |
|---|---|---|
| Abdul Khayyum Abdul Kadir | ababdulkadir | Platform core (database, job queue, model gateway), AI marking, paper ingestion, practice backend; specification |
| Amirul Azmi | azmi3 | All frontend (student, teacher and admin screens); papers and practice-summary backend |
| Hazim Shah Mohamed Sidek | mohamedsidek | Textbook ingestion and retrieval (RAG), "Ask about this question", accounts and teacher-review backend; video |
| Reece Nazrul Irwan | nazrulirwan | Deployment and CI, evaluation, security and threat model |
