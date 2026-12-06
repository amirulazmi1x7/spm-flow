// Point detail (spec: docs/plans/point-detail.md). Two panes: the left one scrolls through
// header → why this point → (request a review) → your answer → all points → Ask; the textbook
// viewer stays on the right. The review request form: docs/plans/review-requests.md.
// Route: /student/answers/:answerId/points/:verdictId (?review=1 opens the request form)
import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent, ReactNode, RefObject } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { ISSUE_TITLE } from "./issues";

type Result = Schemas["AnswerResult"];
type Point = Schemas["PointResult"];
type Explanation = Schemas["PointExplanation"];
type Passage = Schemas["TextbookPassage"];
type PageRef = Schemas["TextbookPageRef"];
type AskResponse = Schemas["AskResponse"];

type Loaded = {
  result: Result;
  point: Point;
  paperName: string;
  questionTitle: string | null; // "1b", when the paper could be loaded
  prompt: string | null;
};

type ReviewOut = Schemas["ReviewRequestOut"];
type Notice = { kind: "sent" } | { kind: "already"; message: string } | null;

type Async<T> = { status: "idle" } | { status: "loading" } | { status: "error"; message: string } | { status: "ok"; data: T };

function message(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

const pageKey = (p: PageRef) => `${p.form}-${p.printed_page}`;

function uniquePages(pages: PageRef[], skip: PageRef[] = []): PageRef[] {
  const seen = new Set(skip.map(pageKey));
  const out: PageRef[] = [];
  for (const p of pages) {
    if (seen.has(pageKey(p))) continue;
    seen.add(pageKey(p));
    out.push(p);
  }
  return out;
}

// --- page ---------------------------------------------------------------------------------------

export default function PointDetailRoute() {
  const { answerId, verdictId } = useParams();
  // A new point is a fresh page: reveal, explanation and the chosen textbook page start over.
  return <PointDetail key={`${answerId}-${verdictId}`} answerId={Number(answerId)} verdictId={Number(verdictId)} />;
}

function PointDetail({ answerId, verdictId }: { answerId: number; verdictId: number }) {
  const [load, setLoad] = useState<{ status: "loading" } | { status: "error"; message: string } | ({ status: "ok" } & Loaded)>({
    status: "loading",
  });
  const [explain, setExplain] = useState<Async<Explanation>>({ status: "idle" });
  const [reveal, setReveal] = useState<Async<Schemas["SchemePointReveal"]>>({ status: "idle" });
  const [study, setStudy] = useState<PageRef[] | null>(null); // null until loaded (or failed → [])
  const [askPages, setAskPages] = useState<PageRef[]>([]);
  const [picked, setPicked] = useState<PageRef | null>(null);
  // Review request (docs/plans/review-requests.md).
  const [params, setParams] = useSearchParams();
  const [form, setForm] = useState<{ open: false } | { open: true; scroll: boolean }>({ open: false });
  const [notice, setNotice] = useState<Notice>(null);
  const [focusButton, setFocusButton] = useState(false);
  const requestButton = useRef<HTMLButtonElement>(null);

  async function loadExplanation() {
    setExplain({ status: "loading" });
    try {
      const data = await unwrap(api.GET("/api/verdicts/{verdict_id}/explanation", { params: { path: { verdict_id: verdictId } } }));
      setExplain({ status: "ok", data });
    } catch (err) {
      setExplain({ status: "error", message: message(err, "Couldn't load the explanation.") });
    }
  }

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        if (!Number.isInteger(answerId) || answerId <= 0) throw new ApiError(404, "not_found", "Answer not found.");
        const result = await unwrap(api.GET("/api/answers/{answer_id}/result", { params: { path: { answer_id: answerId } } }));
        const point = result.points.find((p) => p.verdict_id === verdictId);
        if (!point) throw new ApiError(404, "not_found", "This point isn't part of that answer.");

        // Things that may fail without breaking the page.
        unwrap(api.GET("/api/sub-questions/{sub_question_id}/study-pages", { params: { path: { sub_question_id: result.sub_question_id } } }))
          .then((s) => !cancelled && setStudy(s.pages))
          .catch(() => !cancelled && setStudy([]));
        if (point.verdict !== "miss" && !cancelled) loadExplanation();

        const attempt = await unwrap(api.GET("/api/attempts/{attempt_id}", { params: { path: { attempt_id: result.attempt_id } } }));
        let questionTitle: string | null = null;
        let prompt: string | null = null;
        try {
          const paper = await unwrap(api.GET("/api/papers/{paper_id}", { params: { path: { paper_id: attempt.paper.id } } }));
          for (const q of paper.questions) {
            const sub = q.sub_questions.find((s) => s.id === result.sub_question_id);
            if (sub) {
              questionTitle = `${q.number}${sub.label}`;
              prompt = sub.prompt;
            }
          }
        } catch {
          // e.g. the paper was unpublished after the student started: no label or prompt.
        }
        if (!cancelled) {
          setLoad({
            status: "ok",
            result,
            point,
            paperName: `${attempt.paper.source} ${attempt.paper.year}`,
            questionTitle,
            prompt,
          });
        }
      } catch (err) {
        if (!cancelled) setLoad({ status: "error", message: message(err, "Couldn't load this point.") });
      }
    })();
    return () => {
      cancelled = true;
    };
    // loadExplanation only uses verdictId, which is fixed for this component (keyed by the route).
  }, [answerId, verdictId]);

  // ?review=1 (from Results): open the form once the point is known, then drop the parameter.
  const loaded = load.status === "ok";
  useEffect(() => {
    if (!loaded || load.status !== "ok" || params.get("review") === null) return;
    if (!load.point.counted && !load.point.review) setForm({ open: true, scroll: true });
    const next = new URLSearchParams(params);
    next.delete("review");
    setParams(next, { replace: true });
  }, [loaded, load, params, setParams]);

  useEffect(() => {
    if (!focusButton) return;
    requestButton.current?.focus();
    setFocusButton(false);
  }, [focusButton]);

  function setReview(review: Point["review"], result?: Result) {
    setLoad((l) => {
      if (l.status !== "ok") return l;
      const fresh = result?.points.find((p) => p.verdict_id === verdictId);
      return result && fresh ? { ...l, result, point: fresh } : { ...l, point: { ...l.point, review } };
    });
  }

  function onSent(res: ReviewOut) {
    setForm({ open: false });
    setReview({ review_request_id: res.id, status: res.status, teacher_comment: res.teacher_comment, decided_at: res.decided_at });
    setNotice({ kind: "sent" });
  }

  /** 409 already_requested: show the existing request. Throws if the reload fails (the form keeps the message). */
  async function onAlreadyRequested(serverMessage: string) {
    const result = await unwrap(api.GET("/api/answers/{answer_id}/result", { params: { path: { answer_id: answerId } } }));
    setReview(null, result);
    setForm({ open: false });
    setNotice({ kind: "already", message: serverMessage });
  }

  async function showSchemePoint() {
    setReveal({ status: "loading" });
    try {
      const data = await unwrap(api.GET("/api/verdicts/{verdict_id}/scheme-point", { params: { path: { verdict_id: verdictId } } }));
      setReveal({ status: "ok", data });
      loadExplanation();
    } catch (err) {
      setReveal({ status: "error", message: message(err, "Couldn't load the scheme point.") });
    }
  }

  const passages: Passage[] = useMemo(() => (explain.status === "ok" ? explain.data.passages : []), [explain]);
  const pointPages = useMemo(() => uniquePages(passages), [passages]);
  const questionPages = useMemo(() => uniquePages(study ?? [], pointPages), [study, pointPages]);
  const fromAsk = useMemo(() => uniquePages(askPages, [...pointPages, ...questionPages]), [askPages, pointPages, questionPages]);

  // The first page shown. Fixed once the first loads settle, so a reveal adds chips without jumping.
  const [initial, setInitial] = useState<PageRef | null | undefined>(undefined);
  const isMiss = load.status === "ok" && load.point.verdict === "miss";
  const explainSettled = isMiss || explain.status === "ok" || explain.status === "error";
  useEffect(() => {
    if (initial !== undefined || load.status !== "ok" || study === null || !explainSettled) return;
    setInitial((isMiss ? null : pointPages[0]) ?? study[0] ?? null);
  }, [initial, load.status, study, explainSettled, isMiss, pointPages]);
  const current = picked ?? initial ?? pointPages[0] ?? null;

  if (load.status === "loading") return <FullPageMessage>Loading this point…</FullPageMessage>;
  if (load.status === "error") {
    return (
      <div className="card empty" style={{ margin: 20 }}>
        <p role="alert">{load.message}</p>
        <Link className="btn quiet" to="/student">
          Back to papers
        </Link>
      </div>
    );
  }

  const { result, point } = load;
  const resultsUrl = `/student/attempts/${result.attempt_id}/results?sub=${result.sub_question_id}`;

  return (
    <div className="split point-detail">
      <section className="pane" aria-label="This point">
        {/* 1. Header */}
        <div className="crumbs">
          <Link to="/student">Papers</Link> › {load.paperName} › <Link to={resultsUrl}>Results</Link> › Point {point.code}
        </div>
        <h1>{load.questionTitle ? `Question ${load.questionTitle} · Point ${point.code}` : `Point ${point.code}`}</h1>
        {load.prompt && <p className="sub prompt">{load.prompt}</p>}
        <p className="small muted">
          This answer: {result.marks_awarded ?? 0} of {result.marks} marks · version {result.version}
        </p>

        {/* 2. Why this point */}
        <WhyCard
          point={point}
          reveal={reveal}
          onReveal={showSchemePoint}
          explain={explain}
          formOpen={form.open}
          onRequestReview={() => setForm({ open: true, scroll: false })}
          requestButton={requestButton}
          notice={notice}
        />
        {form.open && (
          <RequestReview
            verdictId={point.verdict_id}
            unrevealedMiss={point.verdict === "miss" && reveal.status === "idle"}
            scroll={form.scroll}
            onSent={onSent}
            onAlreadyRequested={onAlreadyRequested}
            onCancel={() => {
              setForm({ open: false });
              setFocusButton(true);
            }}
          />
        )}

        {/* 3. Your answer */}
        <section className="card" aria-labelledby="your-answer">
          <h2 id="your-answer">Your answer</h2>
          <AnswerHighlight body={result.body} points={result.points} current={point.verdict_id} />
          {!point.quote && <p className="small muted" style={{ marginBottom: 0 }}>Nothing in your answer matched this point.</p>}
        </section>

        {/* 4. All points */}
        <section className="card" aria-labelledby="all-points">
          <h2 id="all-points">All points for this answer</h2>
          <PointList points={result.points} answerId={result.answer_id} current={point.verdict_id} />
        </section>

        {/* 5. Ask */}
        <AskBox subQuestionId={result.sub_question_id} onOpenPage={setPicked} onPages={setAskPages} />
      </section>

      <TextbookPane
        current={current}
        groups={[
          { label: "For this point", pages: pointPages },
          { label: "For this question", pages: questionPages },
          { label: "From your question", pages: fromAsk },
        ]}
        passages={passages}
        loading={study === null}
        onPick={setPicked}
      />
    </div>
  );
}

// --- 2. why this point ---------------------------------------------------------------------------

function WhyCard({
  point,
  reveal,
  onReveal,
  explain,
  formOpen,
  onRequestReview,
  requestButton,
  notice,
}: {
  point: Point;
  reveal: Async<Schemas["SchemePointReveal"]>;
  onReveal: () => void;
  explain: Async<Explanation>;
  formOpen: boolean;
  onRequestReview: () => void;
  requestButton: RefObject<HTMLButtonElement>;
  notice: Notice;
}) {
  const verdictLabel = point.verdict === "hit" ? "Correct:" : point.verdict === "close" ? "Close:" : "Not awarded:";
  const heading =
    point.verdict === "hit" ? "Awarded" : ISSUE_TITLE[point.issue] || (point.verdict === "close" ? "Close, not awarded" : "Not awarded");
  const showExplanation = point.verdict !== "miss" || reveal.status === "ok";

  return (
    <section className={`point why ${point.verdict}`} aria-labelledby="why">
      <h2 id="why">
        <span className="visually-hidden">{verdictLabel} </span>
        {point.code} · {heading.charAt(0).toUpperCase() + heading.slice(1)}
      </h2>

      {point.verdict === "hit" && (
        <>
          {point.expected && (
            <p>
              Scheme point: <span className="expect">"{point.expected}"</span>
            </p>
          )}
          {point.quote && (
            <p>
              You wrote: <span className="quote">{point.quote}</span>
            </p>
          )}
          {!point.counted && <p className="small muted">Correct, but not counted under this question's marking rule.</p>}
        </>
      )}

      {point.verdict === "close" && (
        <>
          <p>{point.reason}</p>
          {point.quote && (
            <p>
              You wrote: <span className="quote">{point.quote}</span>
            </p>
          )}
          {point.expected && (
            <p>
              Scheme expects: <span className="expect">"{point.expected}"</span>
            </p>
          )}
          {point.issue === "misspelled_key_term" && point.intended_term && (
            <p>
              Correct spelling: <span className="expect">{point.intended_term}</span>
            </p>
          )}
        </>
      )}

      {point.verdict === "miss" && (
        <>
          {/* The reason can give the answer away, so on a miss it waits for the reveal. */}
          {point.hint && (
            <div className="hintbox">
              <b>Hint:</b> {point.hint}
            </div>
          )}
          {reveal.status === "idle" && (
            <button type="button" className="btn sm quiet" onClick={onReveal}>
              Show the scheme point
            </button>
          )}
          {reveal.status === "loading" && <p className="small muted">Loading…</p>}
          {reveal.status === "error" && (
            <p className="flag" role="alert">
              {reveal.message}
            </p>
          )}
          {reveal.status === "ok" && point.reason && <p>{point.reason}</p>}
          {reveal.status === "ok" && (
            <p>
              Scheme point: <span className="expect">"{reveal.data.text}"</span>
              {reveal.data.alternatives.length > 0 && (
                <>
                  <br />
                  <span className="small">Also accepted: {reveal.data.alternatives.join("; ")}</span>
                </>
              )}
            </p>
          )}
        </>
      )}

      {point.note && <p className="small muted">{point.note}</p>}

      {showExplanation && (
        <div className="explanation">
          <h3>Why</h3>
          {explain.status === "loading" && <p className="small muted">Loading…</p>}
          {explain.status === "error" && <p className="small muted">Couldn't load the explanation.</p>}
          {explain.status === "ok" &&
            (explain.data.explanation ? (
              <p>{explain.data.explanation}</p>
            ) : (
              <p className="small muted">No explanation has been prepared for this point yet. The textbook page on the right covers it.</p>
            ))}
        </div>
      )}

      {point.review ? (
        <ReviewStatus review={point.review} />
      ) : (
        !point.counted &&
        !formOpen && (
          <button type="button" ref={requestButton} className="btn sm ghost" onClick={onRequestReview} style={{ marginTop: 10 }}>
            Request teacher review
          </button>
        )
      )}
      {notice && <NoticeLine notice={notice} />}
    </section>
  );
}

function ReviewStatus({ review }: { review: NonNullable<Point["review"]> }) {
  const label =
    review.status === "waiting"
      ? "Waiting for your teacher"
      : review.status === "awarded"
        ? "Your teacher awarded this point"
        : "Your teacher kept the mark";
  return (
    <p className="small" style={{ marginBottom: 0 }}>
      <span className={`pill ${review.status === "awarded" ? "ok" : review.status === "kept" ? "" : "info"}`}>{label}</span>
      {review.teacher_comment && <> · "{review.teacher_comment}"</>}
    </p>
  );
}

/** One-off line under the review status, right after sending. Takes focus when it appears. */
function NoticeLine({ notice }: { notice: NonNullable<Notice> }) {
  const ref = useRef<HTMLParagraphElement>(null);
  useEffect(() => ref.current?.focus(), []);
  return (
    <p ref={ref} className="small" role="status" tabIndex={-1} style={{ marginTop: 6, marginBottom: 0 }}>
      {notice.kind === "sent" ? "Sent." : notice.message} You'll find it in <Link to="/student/reviews">My review requests</Link>.
    </p>
  );
}

// --- 2b. request a teacher review -----------------------------------------------------------------

const REASON_MAX = 1000;

function RequestReview({
  verdictId,
  unrevealedMiss,
  scroll,
  onSent,
  onAlreadyRequested,
  onCancel,
}: {
  verdictId: number;
  unrevealedMiss: boolean;
  scroll: boolean;
  onSent: (res: ReviewOut) => void;
  onAlreadyRequested: (message: string) => Promise<void>;
  onCancel: () => void;
}) {
  const [reason, setReason] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [blocked, setBlocked] = useState(false); // the point can't be requested (already awarded, not found)
  const section = useRef<HTMLElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (scroll) section.current?.scrollIntoView({ block: "start" });
    box.current?.focus({ preventScroll: scroll });
  }, [scroll]);

  async function send(e: FormEvent) {
    e.preventDefault();
    const text = reason.trim();
    if (!text || sending || blocked) return;
    setSending(true);
    setError(null);
    try {
      const res = await unwrap(
        api.POST("/api/verdicts/{verdict_id}/review-requests", { params: { path: { verdict_id: verdictId } }, body: { reason: text } }),
      );
      onSent(res);
    } catch (err) {
      if (err instanceof ApiError && err.code === "already_requested") {
        try {
          await onAlreadyRequested(err.message);
          return; // the form is gone
        } catch {
          setError(err.message);
        }
      } else if (err instanceof ApiError && (err.code === "already_awarded" || err.status === 404)) {
        // Defensive: the button only shows for points that aren't counted.
        setError(err.message);
        setBlocked(true);
      } else if (err instanceof ApiError && err.status === 422) {
        setError(`Write a reason of up to ${REASON_MAX} characters.`);
      } else {
        setError("Couldn't send your request. Try again in a minute.");
      }
      setSending(false);
    }
  }

  return (
    <section ref={section} className="card review-form" aria-labelledby="request-review">
      <h2 id="request-review">Request a teacher review</h2>
      <p className="small">
        A teacher will look at this point and decide whether to keep the mark or award it. Your mark stays the same until then.
      </p>
      {unrevealedMiss && (
        <p className="small muted">
          Want to compare with the scheme first? Use <b>Show the scheme point</b> above.
        </p>
      )}
      <form onSubmit={send}>
        <label className="field" htmlFor="review-reason">Why do you think you earned this point?</label>
        <textarea
          id="review-reason"
          ref={box}
          rows={4}
          maxLength={REASON_MAX}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          aria-describedby="review-help review-count"
        />
        <div className="review-form-foot">
          <span id="review-help" className="small muted">
            Explain in a sentence or two. Teachers decide faster when they know what you meant.
          </span>
          <span id="review-count" className="tiny muted">
            {reason.length}/{REASON_MAX}
          </span>
        </div>
        {error && (
          <p className="flag" role="alert">
            {error}
          </p>
        )}
        <div className="row">
          <button type="submit" className="btn" disabled={!reason.trim() || sending || blocked}>
            {sending ? "Sending…" : "Send to a teacher"}
          </button>
          <button type="button" className="btn quiet" onClick={onCancel}>
            Cancel
          </button>
        </div>
      </form>
    </section>
  );
}

// --- 3. your answer, with quotes highlighted ----------------------------------------------------

// Same normalising as the marker (backend/app/llm/text.py `normalise_spacing`): typographic quotes
// and dashes become plain, a no-break space becomes a space, and runs of whitespace become one space.
const TYPOGRAPHY: Record<string, string> = {
  "‘": "'",
  "’": "'",
  "“": '"',
  "”": '"',
  "–": "-",
  "—": "-",
  " ": " ",
};

/** The normalised text, and for each of its characters the index of the original character. */
function normalise(text: string): { norm: string; index: number[] } {
  let norm = "";
  const index: number[] = [];
  let pendingSpace = -1;
  for (let i = 0; i < text.length; i++) {
    const ch = TYPOGRAPHY[text[i]] ?? text[i];
    if (/\s/.test(ch)) {
      if (pendingSpace === -1) pendingSpace = i;
      continue;
    }
    if (pendingSpace !== -1 && norm.length > 0) {
      norm += " ";
      index.push(pendingSpace);
    }
    pendingSpace = -1;
    norm += ch;
    index.push(i);
  }
  return { norm, index };
}

type Range = { start: number; end: number; current: boolean };

/** Where the quote is in `body` (original indices), or null. Must not start or end inside a word. */
function findQuote(body: { norm: string; index: number[] }, quote: string): { start: number; end: number } | null {
  const wanted = normalise(quote).norm;
  if (!wanted) return null;
  const isWord = (c: string | undefined) => c !== undefined && /\w/.test(c);
  let at = body.norm.indexOf(wanted);
  while (at !== -1) {
    const end = at + wanted.length;
    const okStart = !(isWord(body.norm[at - 1]) && isWord(body.norm[at]));
    const okEnd = !(isWord(body.norm[end - 1]) && isWord(body.norm[end]));
    if (okStart && okEnd) return { start: body.index[at], end: body.index[end - 1] + 1 };
    at = body.norm.indexOf(wanted, at + 1);
  }
  return null;
}

function AnswerHighlight({ body, points, current }: { body: string; points: Point[]; current: number }) {
  const ranges = useMemo(() => {
    const normBody = normalise(body);
    const found: Range[] = [];
    for (const p of points) {
      if (!p.quote) continue;
      const r = findQuote(normBody, p.quote);
      if (r) found.push({ ...r, current: p.verdict_id === current });
    }
    // This point's range wins an overlap; otherwise the earlier-starting one does.
    found.sort((a, b) => Number(b.current) - Number(a.current) || a.start - b.start);
    const kept: Range[] = [];
    for (const r of found) {
      if (kept.every((k) => r.end <= k.start || r.start >= k.end)) kept.push(r);
    }
    return kept.sort((a, b) => a.start - b.start);
  }, [body, points, current]);

  const parts: ReactNode[] = [];
  let at = 0;
  ranges.forEach((r, i) => {
    if (r.start > at) parts.push(body.slice(at, r.start));
    parts.push(
      <mark key={i} className={r.current ? "mark-this" : undefined}>
        {body.slice(r.start, r.end)}
      </mark>,
    );
    at = r.end;
  });
  if (at < body.length) parts.push(body.slice(at));

  return <p className="answer-body">{parts}</p>;
}

// --- 4. all points ------------------------------------------------------------------------------

function PointList({ points, answerId, current }: { points: Point[]; answerId: number; current: number }) {
  return (
    <ol className="point-list">
      {points.map((p) => {
        const label =
          p.counted && !p.awarded ? "Awarded by teacher" : p.verdict === "hit" ? "Correct" : p.verdict === "close" ? "Close" : "Not awarded";
        const text = p.verdict === "miss" ? <span className="muted">Hidden until you open it</span> : p.expected;
        const inner = (
          <>
            <b>{p.code}</b> · {label}
            {text && <> · {text}</>}
          </>
        );
        return (
          <li key={p.verdict_id} className={`point ${p.verdict}`} aria-current={p.verdict_id === current ? "true" : undefined}>
            {p.verdict_id === current ? (
              <span>
                {inner} <span className="tiny muted">(this point)</span>
              </span>
            ) : (
              <Link to={`/student/answers/${answerId}/points/${p.verdict_id}`}>{inner}</Link>
            )}
          </li>
        );
      })}
    </ol>
  );
}

// --- 5. ask -------------------------------------------------------------------------------------

const ASK_MAX = 300;

function AskBox({
  subQuestionId,
  onOpenPage,
  onPages,
}: {
  subQuestionId: number;
  onOpenPage: (p: PageRef) => void;
  onPages: (pages: PageRef[]) => void;
}) {
  const [text, setText] = useState("");
  const [pending, setPending] = useState(false);
  const [answer, setAnswer] = useState<AskResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function ask() {
    setPending(true);
    setError(null);
    try {
      const res = await unwrap(
        api.POST("/api/sub-questions/{sub_question_id}/ask", {
          params: { path: { sub_question_id: subQuestionId } },
          body: { question: text.trim() },
        }),
      );
      setAnswer(res);
      onPages(res.covered ? res.sentences.map((s) => s.source) : res.pages);
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      setError(
        err instanceof ApiError && (status === 429 || status === 404)
          ? err.message
          : "The tutor isn't available right now. Try again in a minute.",
      );
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="card ask" aria-labelledby="ask">
      <h2 id="ask">Ask about this question</h2>
      <p className="small muted">Answers come only from your textbook, and each sentence shows its page.</p>
      <label className="visually-hidden" htmlFor="ask-text">
        Your question
      </label>
      <textarea
        id="ask-text"
        maxLength={ASK_MAX}
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="e.g. Why does lactic acid build up during exercise?"
      />
      <div className="spread" style={{ marginTop: 6 }}>
        <span className="tiny muted">
          {text.length}/{ASK_MAX}
        </span>
        <button type="button" className="btn sm" onClick={ask} disabled={pending || !text.trim()}>
          {pending ? "Asking…" : "Ask"}
        </button>
      </div>
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {answer && (
        <div className="ask-answer" aria-live="polite">
          {answer.covered ? (
            answer.sentences.map((s, i) => (
              <p key={i}>
                {s.text}{" "}
                <button type="button" className="linkish small" onClick={() => onOpenPage(s.source)}>
                  Form {s.source.form} p. {s.source.printed_page}
                </button>
              </p>
            ))
          ) : (
            <>
              <p>{answer.message}</p>
              {answer.pages.length > 0 && (
                <p className="small">
                  Closest pages:{" "}
                  {answer.pages.map((pg, i) => (
                    <span key={pageKey(pg)}>
                      {i > 0 && ", "}
                      <button type="button" className="linkish" onClick={() => onOpenPage(pg)}>
                        Form {pg.form} p. {pg.printed_page}
                      </button>
                    </span>
                  ))}
                </p>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}

// --- right pane: textbook viewer ----------------------------------------------------------------

function TextbookPane({
  current,
  groups,
  passages,
  loading,
  onPick,
}: {
  current: PageRef | null;
  groups: { label: string; pages: PageRef[] }[];
  passages: Passage[];
  loading: boolean;
  onPick: (p: PageRef) => void;
}) {
  const [broken, setBroken] = useState<string | null>(null);
  const here = current ? passages.filter((p) => p.form === current.form && p.printed_page === current.printed_page) : [];

  return (
    <section className="pane paper textbook" aria-labelledby="related-pages">
      <h2 id="related-pages">Related textbook pages</h2>
      {groups
        .filter((g) => g.pages.length > 0)
        .map((g) => (
          <div key={g.label} className="chips">
            <span className="tiny muted">{g.label}</span>
            {g.pages.map((pg) => {
              const on = current !== null && pageKey(current) === pageKey(pg);
              return (
                <button key={pageKey(pg)} type="button" className={`pill chip${on ? " on" : ""}`} aria-pressed={on} onClick={() => onPick(pg)}>
                  F{pg.form} p.{pg.printed_page}
                </button>
              );
            })}
          </div>
        ))}

      {current === null ? (
        <div className="card empty">{loading ? "Loading…" : "No textbook page is linked to this question yet."}</div>
      ) : (
        <>
          <div className="spread page-nav">
            <button
              type="button"
              className="btn sm quiet"
              disabled={current.printed_page <= 1}
              onClick={() => onPick({ form: current.form, printed_page: current.printed_page - 1 })}
            >
              ‹ Prev
            </button>
            <b className="small">
              Biology Form {current.form}, page {current.printed_page}
            </b>
            <button type="button" className="btn sm quiet" onClick={() => onPick({ form: current.form, printed_page: current.printed_page + 1 })}>
              Next ›
            </button>
          </div>
          <div className="card page-image">
            {broken === pageKey(current) ? (
              <p className="muted">This page isn't available.</p>
            ) : (
              <img
                key={pageKey(current)}
                src={`/api/textbook/${current.form}/pages/${current.printed_page}`}
                alt={`Biology Form ${current.form}, page ${current.printed_page}`}
                onError={() => setBroken(pageKey(current))}
              />
            )}
          </div>
          {here.map((p) => (
            <div key={p.chunk_id} className="card passage">
              <div className="tiny muted">
                From the textbook, {p.section_code} {p.chapter_title}
              </div>
              <p className="small">{passageBody(p.text)}</p>
            </div>
          ))}
        </>
      )}
    </section>
  );
}

/** A chunk starts with a context header line ("Form 4 · Chapter 7 …"); the student sees the body. */
function passageBody(content: string): string {
  const newline = content.indexOf("\n");
  return newline === -1 ? content : content.slice(newline + 1).trim();
}
