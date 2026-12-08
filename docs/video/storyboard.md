# Video storyboard

Plan for `docs/video/demo.mp4` (requirements.md T10; schedule: Hazim, Dec 6 plan, Dec 7 record,
Dec 8 commit). Length **2:17** (limits 1:45–2:30, so 13 s spare at each end). It has to make sense
without sound, so every shot has a caption.

## Setup

- **App:** the deployed app if `/api/health` answers on the VM; otherwise run it locally with
  `docker compose up` (`http://localhost:8080`). Either way it runs the **real model**
  (`MODEL_PROVIDER=vertex`), not the mock: T10 asks for the real application, and mock verdicts would
  not show what the AI does.
- **Content:** the content pack loaded with `load_content`: the 5 trial papers, textbook pages, chunks,
  scheme-point links and explanations. The video uses **one real trial paper**. Choose its
  sub-question in the dry run. It needs a stored explanation that is **grounded** (not a
  restatement), at least one linked textbook page, and a scheme with 3 or more points, so one answer
  can show ✅, ⚠️ and ❌ at once.
- **Accounts:** the synthetic seed accounts only: `student@demo.test` and `teacher@demo.test`. The
  password comes from `DEMO_PASSWORD` and shows only as dots.
- **Prepared inputs** (kept with the source clips, outside Git): one first answer with a correct
  point, a near-miss wording and a missing point; one rewrite that fixes the missing point; one Ask
  question about the sub-question; one review reason; one teacher comment. Test each one before
  recording, so a slow or unexpected model reply does not spoil a take.
- **Text on screen:** only what the app itself shows. No trial-paper or textbook text in captions or
  title cards; no scheme text typed by us.

## Shot list

| # | Time | Length | Screen (spec #) · account | What happens | Caption |
|---|---|---|---|---|---|
| 1 | 0:00–0:12 | 12 s | Title card (no app) | The problem and the user | SPM Biology Paper 2 is marked point by point. Students who know the biology still lose marks because of how they word it. |
| 2 | 0:12–0:18 | 6 s | Sign in (1) · student | Sign in (password as dots) | A Form 5 student signs in (synthetic demo account). |
| 3 | 0:18–0:25 | 7 s | Paper library (2) · student | Pick the trial paper | Pick a state trial paper. Unfinished attempts get a Continue card. |
| 4 | 0:25–0:42 | 17 s | Practice (3) · student | Paste the first answer; "saved" shows; click **Mark**; cut while it shows "marking…" | Question on the left, answer on the right, saved as you type. Mark: the AI checks the answer against each scheme point. |
| 5 | 0:42–0:56 | 14 s | Results (5) · student | Marks for the sub-question; one ✅, one ⚠️, one ❌ | ✅ quotes the words that earned the point. ⚠️ is close: here is the expected wording. ❌ gives a hint and a textbook page, not the answer. |
| 6 | 0:56–1:10 | 14 s | Point detail (6) with the textbook viewer (4) · student | Open the ❌ point: explanation, textbook page, Study this topic first | Each point has an explanation taken from a textbook passage, with the page beside it. |
| 7 | 1:10–1:22 | 12 s | Point detail, Ask box (6) · student | Ask the prepared question; the answer cites sentences and pages; click a cited page | Ask about this question: answers come only from textbook passages, and every quote is checked against them. |
| 8 | 1:22–1:30 | 8 s | Results (5) · student | Rewrite and mark again; the ❌ turns ✅ and the mark goes up | Rewrite and mark again. Every version is kept. |
| 9 | 1:30–1:38 | 8 s | Point detail form → My review requests (7) · student | Request a teacher review of the ⚠️ point with the prepared reason; it shows as Waiting | Disagree with the AI? Ask a teacher to review the point. |
| 10 | 1:38–1:50 | 12 s | Review queue (9) → Review a point (10) · teacher | Open the request: the AI's verdict, quote and reason, and the passages it used; award the point with a comment | The teacher sees why the AI decided and can override it. The AI's own verdict is kept. |
| 11 | 1:50–1:58 | 8 s | Practice summary (8) · student | "Teacher awarded" badge; points by topic; first try vs. after feedback; suggested chapters | Progress by topic, and which chapters to study next. |
| 12 | 1:58–2:12 | 14 s | Architecture card (no app) | Diagram: question + scheme + student answer → Gemini marks each point; textbook → chunks → hybrid search (keywords + embeddings) → explanations and Ask; teacher review and admin checks around it | How we check it: two people labelled 83 points and agreed on 94% (κ 0.87). The right textbook page is in the top 5 results for 74% of points. Held-out marking score: [from evaluation.md §5]. |
| 13 | 2:12–2:17 | 5 s | Team card (no app) | Project name, the four members and their parts | SPM Flow · Abdul Khayyum · Amirul · Hazim · Reece |

Numbers in shot 12 come from `docs/evaluation.md` §4 (agreement), `eval/retrieval/` (retrieval) and §5
(held-out run). If the held-out run has no result at recording time, drop that sentence and keep the
two human-checked numbers. Do not show a dev-split score: dev was used for tuning.

**If the cut runs long:** merge shots 8 and 9 into one 10 s shot (saves 6 s), then shorten shot 3 to
4 s. **If it runs short:** add a 6 s admin shot after shot 11. Accepted wordings (14) at
`admin@demo.test`, captioned "Admins approve wordings teachers suggest, and check every extracted
paper before students see it."

## Before recording

- Browser: a clean profile or a guest window; no bookmarks bar, extensions, DevTools, or other tabs.
  The address bar shows only `localhost:8080` or the VM's address.
- No terminal, editor, `.env`, GCP console, or notification on screen at any time.
- Check every frame of the render: no password, key, project ID, real name or email (only
  `*@demo.test`), and all text readable at 720p.

## Risks

- **Real model locally.** `docker-compose.yml` reads `MODEL_PROVIDER` and `GOOGLE_CLOUD_PROJECT` from
  `.env`, but mounts no Google credentials into the containers. Check in a dry run that marking and
  Ask reach Vertex locally. If they don't, ask Khayyum (he owns the compose file) before changing it.
- **Marking time.** A cold Mark can take several seconds and the first Ask after a load builds the
  search index (about a minute). Run one Mark and one Ask before recording; cut the waits.
- **Copyright.** The trial paper and textbook pages appear only as the app shows them, for a few
  seconds each. The source clips and prepared inputs stay outside the repo; only `demo.mp4` is
  committed.
- **Size.** `demo.mp4` must be 50 MB or less: render at 1080p and a moderate bit rate, or 720p.
