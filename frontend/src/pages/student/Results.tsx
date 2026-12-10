// Results for one attempt, one question at a time (/student/attempts/:id/results?q=2).
// Layout and look: docs/plans/redesign-results.md (redesign part 2).
//
// - Hero with the paper score circled in red pen; a key of the pen marks; the question list on
//   the left; on the right each sub-question's answer (quotes highlighted) and one row per scheme
//   point: tick (earned), squiggle (close, not awarded), cross (missing: the hint first, the full
//   point only on request).
// - "Rewrite and mark again" saves a new version, marks it and shows the new result.
//   Earlier versions stay in the history.
// - Shows the latest *marked* version of each answer: a rewrite that isn't marked yet
//   stays in the rewrite box.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { AnswerBox, QuoteText, quoteKind } from "../../components/pen/AnswerBox";
import { delay, motionOn, useReveal } from "../../components/motion/useReveal";
import { PenScore } from "../../components/pen/PenScore";
import { VerdictMark } from "../../components/pen/VerdictMark";
import type { Mark } from "../../components/pen/VerdictMark";
import { ISSUE_TITLE } from "./issues";

type Attempt = Schemas["AttemptDetail"];
type AnswerOut = Schemas["AnswerOut"];
type Paper = Schemas["PaperDetail"];
type SubQuestion = Schemas["SubQuestionOut"];
type Result = Schemas["AnswerResult"];
type Point = Schemas["PointResult"];

function message(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

/** The answer id and marks of the latest marked version, if any. */
function latestMarked(answer: AnswerOut | undefined): { answerId: number; marks: number } | null {
  if (!answer) return null;
  if (answer.marking_status === "marked") return { answerId: answer.answer_id, marks: answer.marks_awarded ?? 0 };
  const earlier = [...answer.earlier_versions].reverse().find((v) => v.marked_at != null);
  return earlier ? { answerId: earlier.answer_id, marks: earlier.marks_awarded ?? 0 } : null;
}

const BOOK_ICON = (
  <svg
    width="16"
    height="16"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth={1.8}
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M2 5c3-1.5 6.5-1.5 10 1 3.5-2.5 7-2.5 10-1v14c-3-1.5-6.5-1.5-10 1-3.5-2.5-7-2.5-10-1Z" />
    <path d="M12 6v14" />
  </svg>
);

const TICK_ICON = (
  <svg
    width="16"
    height="16"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth={2.2}
    strokeLinecap="round"
    strokeLinejoin="round"
    aria-hidden="true"
  >
    <path d="M4 12.5 9.5 18 20 6" />
  </svg>
);

export default function Results() {
  const { attemptId: idParam } = useParams();
  const attemptId = Number(idParam);
  const [params] = useSearchParams();

  const [load, setLoad] = useState<
    { status: "loading" } | { status: "error"; message: string } | { status: "ok"; attempt: Attempt; paper: Paper }
  >({ status: "loading" });

  const reloadAttempt = useCallback(async () => {
    const attempt = await unwrap(
      api.GET("/api/attempts/{attempt_id}", {
        params: { path: { attempt_id: attemptId } },
      }),
    );
    setLoad((prev) => (prev.status === "ok" ? { ...prev, attempt } : prev));
    return attempt;
  }, [attemptId]);

  useEffect(() => {
    let cancelled = false;
    if (!Number.isInteger(attemptId) || attemptId <= 0) {
      setLoad({ status: "error", message: "Attempt not found." });
      return;
    }
    (async () => {
      try {
        const attempt = await unwrap(
          api.GET("/api/attempts/{attempt_id}", {
            params: { path: { attempt_id: attemptId } },
          }),
        );
        const paper = await unwrap(
          api.GET("/api/papers/{paper_id}", {
            params: { path: { paper_id: attempt.paper.id } },
          }),
        );
        if (!cancelled) setLoad({ status: "ok", attempt, paper });
      } catch (err) {
        if (!cancelled)
          setLoad({
            status: "error",
            message: message(err, "Couldn't load your results."),
          });
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [attemptId]);

  const answers = useMemo(() => {
    const map = new Map<number, AnswerOut>();
    if (load.status === "ok") for (const a of load.attempt.answers) map.set(a.sub_question_id, a);
    return map;
  }, [load]);

  // Load and scroll motion: docs/plans/redesign-scroll.md. Called before the early returns.
  const rootRef = useRef<HTMLDivElement>(null);
  useReveal(rootRef, load.status === "ok");

  if (load.status === "loading") return <FullPageMessage>Loading your results…</FullPageMessage>;
  if (load.status === "error") {
    return (
      <div className="card empty">
        <p role="alert">{load.message}</p>
        <Link className="btn quiet" to="/student/biology">
          Back to papers
        </Link>
      </div>
    );
  }

  const { attempt, paper } = load;
  const questions = paper.questions;
  // ?sub= (from the practice screen) picks that sub-question's question; ?q= picks by number.
  const subParam = Number(params.get("sub"));
  const fromSub = questions.findIndex((q) => q.sub_questions.some((s) => s.id === subParam));
  const fromQ = questions.findIndex((q) => q.number === Number(params.get("q")));
  const index = fromSub >= 0 ? fromSub : fromQ >= 0 ? fromQ : 0;
  const question = questions[index];

  const totals = questions.map((q) => {
    let got = 0;
    let of = 0;
    for (const s of q.sub_questions) {
      const m = latestMarked(answers.get(s.id));
      if (m) {
        got += m.marks;
        of += s.marks;
      }
    }
    return { got, of };
  });
  const notMarkedMarks = questions
    .flatMap((q) => q.sub_questions)
    .filter((s) => !s.markable)
    .reduce((sum, s) => sum + s.marks, 0);
  const p = attempt.progress;
  const closed = attempt.status === "closed";
  const title = `${paper.source} ${paper.year}`;
  const topics = question
    ? [...new Set(question.sub_questions.map((s) => s.topic?.chapter_title).filter((t): t is string => !!t))]
    : [];

  return (
    <div className="results" ref={rootRef}>
      <div className="results-first">
        <nav className="crumbs" aria-label="Breadcrumb">
          <Link to="/student/biology">Biology</Link> › {title} › <Link to={`/student/attempts/${attempt.id}`}>Practice</Link> ›{" "}
          <span aria-current="page">Results</span>
        </nav>

        <section className="results-hero" aria-labelledby="res-h">
          <div className="results-hero-text">
            <p className="results-kicker">Results</p>
            <h1 id="res-h" className={title.length > 16 ? "results-title results-title-long" : "results-title"}>
              <span className="line-mask" data-line data-onload style={delay(120)}>
                <span>{title}</span>
              </span>
            </h1>
            <p className="results-subtitle" data-reveal data-onload style={delay(0)}>
              Biology {paper.paper_code}, Section {paper.section}
            </p>
          </div>
          <div className="results-hero-score">
            {p.marks_marked > 0 ? (
              <PenScore got={p.marks_awarded} of={p.marks_marked} size="xl" circled draw />
            ) : (
              <p className="results-nothing">Nothing marked yet</p>
            )}
            {notMarkedMarks > 0 && (
              <p className="results-caption">
                {notMarkedMarks} mark{notMarkedMarks === 1 ? " is" : "s are"} for drawings, tables or graphs (not
                marked)
              </p>
            )}
          </div>
        </section>
      </div>

      <div className="results-key">
        <ul className="results-key-list" aria-label="Key">
          <li data-reveal style={delay(0)}>
            <VerdictMark mark="hit" size={24} />
            Earned
          </li>
          <li data-reveal style={delay(70)}>
            <VerdictMark mark="close" size={24} />
            Close, not awarded
          </li>
          <li data-reveal style={delay(140)}>
            <VerdictMark mark="miss" size={24} />
            Missing
          </li>
        </ul>
        <p className="results-disclaimer">
          Marks follow the answer scheme. Real SPM examiners can differ. If you think you earned a point, request a
          teacher review on that point.
        </p>
      </div>

      <div className="results-body">
        <nav className="results-qlist" aria-labelledby="ql-h">
          <h2 id="ql-h">Questions</h2>
          {questions.map((q, i) => (
            <Link
              key={q.id}
              to={`?q=${q.number}`}
              className={i === index ? "on" : undefined}
              aria-current={i === index ? "true" : undefined}
              data-reveal
              style={delay(40 * Math.min(i, 6))}
            >
              <span className="results-qrow">
                <span>Question {q.number}</span>
                <span className="results-qscore">{totals[i].of > 0 ? `${totals[i].got} / ${totals[i].of}` : "—"}</span>
              </span>
              <span className="results-bar" aria-hidden="true">
                <span
                  style={{
                    width: `${totals[i].of > 0 ? (100 * totals[i].got) / totals[i].of : 0}%`,
                  }}
                />
              </span>
            </Link>
          ))}
          <Link
            className="btn full"
            to={`/student/attempts/${attempt.id}/summary`}
            data-reveal
            style={delay(40 * Math.min(questions.length, 6))}
          >
            My progress →
          </Link>
          <Link
            className="btn quiet full"
            to={`/student/attempts/${attempt.id}`}
            data-reveal
            style={delay(40 * Math.min(questions.length + 1, 6))}
          >
            ← Back to practice
          </Link>
        </nav>

        <article className="results-main" aria-labelledby="q-h">
          {question ? (
            <>
              <div className="results-qhead" data-reveal style={delay(0)}>
                <div>
                  <h2 id="q-h">
                    Question {question.number} <span className="results-of">of {questions.length}</span>
                  </h2>
                  {topics.length > 0 && <p className="results-topic">{topics.join(" · ")}</p>}
                </div>
                {totals[index].of > 0 && <PenScore got={totals[index].got} of={totals[index].of} size="lg" />}
              </div>
              {question.sub_questions.map((sub) => (
                <SubResult
                  key={sub.id}
                  attemptId={attempt.id}
                  sub={sub}
                  answer={answers.get(sub.id)}
                  readOnly={closed}
                  focus={sub.id === subParam}
                  onChanged={reloadAttempt}
                />
              ))}
            </>
          ) : (
            <p className="empty">This paper has no questions.</p>
          )}
        </article>
      </div>
    </div>
  );
}

// --- one sub-question ---------------------------------------------------------------------------

interface SubResultProps {
  attemptId: number;
  sub: SubQuestion;
  answer: AnswerOut | undefined;
  readOnly: boolean;
  focus: boolean;
  onChanged: () => Promise<Attempt>;
}

function SubResult({ attemptId, sub, answer, readOnly, focus, onChanged }: SubResultProps) {
  const marked = latestMarked(answer);
  const [result, setResult] = useState<
    { status: "idle" } | { status: "loading" } | { status: "error"; message: string } | { status: "ok"; result: Result }
  >({ status: "idle" });

  useEffect(() => {
    if (!marked) {
      setResult({ status: "idle" });
      return;
    }
    let cancelled = false;
    setResult({ status: "loading" });
    unwrap(
      api.GET("/api/answers/{answer_id}/result", {
        params: { path: { answer_id: marked.answerId } },
      }),
    )
      .then((r) => !cancelled && setResult({ status: "ok", result: r }))
      .catch((err: unknown) => {
        if (!cancelled)
          setResult({
            status: "error",
            message: message(err, "Couldn't load this result."),
          });
      });
    return () => {
      cancelled = true;
    };
  }, [marked?.answerId]); // eslint-disable-line react-hooks/exhaustive-deps

  // Scroll here once this result is drawn (results above it load first or at the same time).
  const ready = result.status === "ok" || result.status === "error" || !marked;
  useEffect(() => {
    if (focus && ready) {
      const t = window.setTimeout(
        () =>
          document.getElementById(`sub-${sub.id}`)?.scrollIntoView({
            block: "start",
            behavior: motionOn() ? "smooth" : "auto",
          }),
        300,
      );
      return () => window.clearTimeout(t);
    }
  }, [focus, ready, sub.id]);

  const heading = (
    <div className="results-subhead">
      <div>
        <h3>
          <span className="results-label">{sub.label}</span>
          <span className="results-prompt">{sub.prompt}</span>
        </h3>
        {result.status === "ok" && <RuleLine result={result.result} />}
      </div>
      {marked ? (
        <PenScore got={marked.marks} of={sub.marks} size="md" />
      ) : (
        <span className="results-noscore">— / {sub.marks}</span>
      )}
    </div>
  );

  if (!sub.markable) {
    return (
      <section className="results-sub" id={`sub-${sub.id}`} data-reveal style={delay(0)}>
        {heading}
        <p className="results-note">
          Not marked by the app ({sub.answer_type}). Compare your work with the scheme yourself.
        </p>
      </section>
    );
  }

  if (!marked) {
    const status = answer?.marking_status;
    return (
      <section className="results-sub" id={`sub-${sub.id}`} data-reveal style={delay(0)}>
        {heading}
        <p className="results-note">
          {status === "queued" || status === "marking"
            ? "Still being marked. Check back in a moment."
            : status === "failed"
              ? "This answer couldn't be marked. Try Mark again on the practice screen."
              : answer?.body.trim()
                ? "Not marked yet."
                : "Not answered."}{" "}
          <Link to={`/student/attempts/${attemptId}`}>Go to practice</Link>
        </p>
      </section>
    );
  }

  return (
    <section className="results-sub" id={`sub-${sub.id}`} data-reveal style={delay(0)}>
      {heading}
      {result.status === "loading" && <p className="results-note">Loading…</p>}
      {result.status === "error" && (
        <p className="form-error" role="alert">
          {result.message}
        </p>
      )}
      {result.status === "ok" && (
        <>
          <p className="results-answer-label">
            Your answer
            {result.result.version > 1 ? ` · version ${result.result.version}` : ""}
          </p>
          <AnswerBox body={result.result.body} points={result.result.points} />
          <ul className="results-points">
            {result.result.points.map((pt) => (
              <PointRow key={pt.verdict_id} point={pt} answerId={result.result.answer_id} />
            ))}
          </ul>
        </>
      )}
      {!readOnly && answer && (
        <Rewrite
          key={answer.answer_id}
          attemptId={attemptId}
          sub={sub}
          answer={answer}
          fullMarks={marked.marks >= sub.marks}
          onChanged={onChanged}
        />
      )}
    </section>
  );
}

function RuleLine({ result }: { result: Result }) {
  const n = result.points.length;
  const parts: string[] = [];
  if (result.rule_type === "any_n" && result.rule_n != null) parts.push(`Any ${result.rule_n} of ${n} points`);
  if (result.scheme_kind === "sample") parts.push("sample answer: the same idea in other words is accepted");
  if (result.scheme_kind === "any_relevant") parts.push("any relevant answer is accepted");
  if (result.scheme_kind === "exact") parts.push("the scheme's wording (or an accepted alternative) is needed");
  if (result.scheme_kind === "f_plus_p") parts.push("a fact (F) counts only with its explanation (P)");
  if (parts.length === 0) return null;
  const text = parts.join(" · ");
  return <p className="results-rule">{text[0].toUpperCase() + text.slice(1)}</p>;
}

// --- one scheme point -----------------------------------------------------------------------------

/** The pen mark and its words. A tick only ever means the point earned its mark. */
function verdictLook(point: Point): {
  mark: Mark;
  label: string;
  muted: string;
} {
  if (point.counted && !point.awarded) return { mark: "hit", label: "Awarded by a teacher", muted: "" };
  if (point.verdict === "hit") {
    if (point.awarded) return { mark: "hit", label: "Earned", muted: "" };
    // Unawarded hit: misspelt (issue set) or its F + P partner is missing (issue "none").
    const text = ISSUE_TITLE[point.issue] || "correct, not counted";
    return {
      mark: "close",
      label: text[0].toUpperCase() + text.slice(1),
      muted: text,
    };
  }
  if (point.verdict === "close") {
    const text = ISSUE_TITLE[point.issue] || "close, not awarded";
    return {
      mark: "close",
      label: text[0].toUpperCase() + text.slice(1),
      muted: text,
    };
  }
  const text = ISSUE_TITLE[point.issue] || "not awarded";
  return {
    mark: "miss",
    label: text[0].toUpperCase() + text.slice(1),
    muted: text,
  };
}

function PointRow({ point, answerId }: { point: Point; answerId: number }) {
  const look = verdictLook(point);
  const teacherAwarded = point.counted && !point.awarded;
  const explainTo = `/student/answers/${answerId}/points/${point.verdict_id}`;
  const canRequest = !point.counted && !point.review;

  return (
    <li className="results-point">
      <VerdictMark mark={look.mark} label={look.label} />
      <div className="results-point-body">
        <p className="results-point-title">
          <b>{point.code}</b>
          {point.verdict === "hit" && point.expected ? ` ${point.expected}` : ""}
          {look.muted && <span className="results-muted"> {look.muted}</span>}
          {point.quote && (
            <>
              <span className="results-muted"> you wrote </span>
              <QuoteText kind={quoteKind(point)}>{point.quote}</QuoteText>
            </>
          )}
          {teacherAwarded && <span className="pill ok results-pill">Awarded by a teacher</span>}
        </p>

        {/* On a miss the reason can give the answer away, so MissHint shows it only after the reveal. */}
        {point.verdict === "close" && <p>{point.reason}</p>}
        {point.intended_term && (
          <p>
            It is spelled <b>{point.intended_term}</b>.
          </p>
        )}
        {point.verdict === "close" && point.expected && (
          <p>
            The scheme expects: <b>"{point.expected}"</b>
          </p>
        )}
        {point.verdict === "miss" && <MissHint point={point} />}
        {point.note && <p className="results-small">{point.note}</p>}
        {point.textbook_pages.length > 0 && (
          <p className="results-small">
            Related textbook pages:{" "}
            {point.textbook_pages.map((pg, i) => (
              <span key={`${pg.form}-${pg.printed_page}`}>
                {i > 0 && ", "}
                <a href={`/api/textbook/${pg.form}/pages/${pg.printed_page}`} target="_blank" rel="noreferrer">
                  Form {pg.form} p. {pg.printed_page}
                </a>
              </span>
            ))}
          </p>
        )}
        {point.review && <ReviewLine review={point.review} />}

        {point.verdict === "hit" ? (
          <p className="results-small">
            <Link to={explainTo}>Explain + textbook →</Link>
            {canRequest && (
              <>
                {" · "}
                <Link to={`${explainTo}?review=1`}>Request teacher review</Link>
              </>
            )}
          </p>
        ) : (
          <div className="results-actions">
            <Link className="btn ghost" to={explainTo}>
              {BOOK_ICON}
              Explain + textbook
            </Link>
            {canRequest && (
              <Link className="btn quiet" to={`${explainTo}?review=1`}>
                Request teacher review
              </Link>
            )}
          </div>
        )}
      </div>
    </li>
  );
}

function MissHint({ point }: { point: Point }) {
  const [reveal, setReveal] = useState<
    | { status: "hidden" }
    | { status: "loading" }
    | { status: "error"; message: string }
    | { status: "ok"; text: string; alternatives: string[] }
  >({ status: "hidden" });

  async function show() {
    setReveal({ status: "loading" });
    try {
      const sp = await unwrap(
        api.GET("/api/verdicts/{verdict_id}/scheme-point", {
          params: { path: { verdict_id: point.verdict_id } },
        }),
      );
      setReveal({ status: "ok", text: sp.text, alternatives: sp.alternatives });
    } catch (err) {
      setReveal({
        status: "error",
        message: message(err, "Couldn't load the scheme point."),
      });
    }
  }

  return (
    <div className="results-hint">
      {point.hint && <p>Hint: {point.hint}</p>}
      {reveal.status === "hidden" && (
        <button type="button" className="linkish results-reveal" onClick={show}>
          Show the scheme point →
        </button>
      )}
      {reveal.status === "loading" && <p className="results-small">Loading…</p>}
      {reveal.status === "error" && <p className="flag">{reveal.message}</p>}
      {reveal.status === "ok" && (
        <>
          {point.reason && <p>{point.reason}</p>}
          <p>
            Scheme point: <b>"{reveal.text}"</b>
            {reveal.alternatives.length > 0 && (
              <> · also accepted: {reveal.alternatives.map((a) => `"${a}"`).join(", ")}</>
            )}
          </p>
        </>
      )}
    </div>
  );
}

function ReviewLine({ review }: { review: NonNullable<Point["review"]> }) {
  const label =
    review.status === "waiting"
      ? "Teacher review requested"
      : review.status === "awarded"
        ? "Teacher awarded the point"
        : "Teacher kept the mark";
  return (
    <p className="results-small">
      <span className={`pill ${review.status === "awarded" ? "ok" : review.status === "kept" ? "" : "info"}`}>
        {label}
      </span>
      {review.teacher_comment && <> · "{review.teacher_comment}"</>}
    </p>
  );
}

// --- rewrite and mark again -------------------------------------------------------------------------

interface RewriteProps {
  attemptId: number;
  sub: SubQuestion;
  answer: AnswerOut;
  fullMarks: boolean;
  onChanged: () => Promise<Attempt>;
}

function Rewrite({ attemptId, sub, answer, fullMarks, onChanged }: RewriteProps) {
  const subId = sub.id;
  const unmarkedDraft = answer.marking_status === "draft";
  const [open, setOpen] = useState(unmarkedDraft);
  const [body, setBody] = useState(answer.body);
  const [state, setState] = useState<{
    busy: boolean;
    note: string | null;
    error: string | null;
  }>({
    busy: false,
    note: null,
    error: null,
  });

  async function waitForMarking() {
    const started = Date.now();
    for (;;) {
      await new Promise((r) => setTimeout(r, Date.now() - started < 5000 ? 1000 : 2000));
      const status = await unwrap(
        api.GET("/api/attempts/{attempt_id}/status", {
          params: { path: { attempt_id: attemptId } },
        }),
      );
      const mine = status.sub_questions.find((s) => s.sub_question_id === subId);
      if (!mine || (mine.marking_status !== "queued" && mine.marking_status !== "marking")) return mine;
    }
  }

  async function markAgain() {
    if (!body.trim()) return;
    setState({ busy: true, note: "Saving…", error: null });
    try {
      await unwrap(
        api.PUT("/api/attempts/{attempt_id}/answers/{sub_question_id}", {
          params: { path: { attempt_id: attemptId, sub_question_id: subId } },
          body: { body },
        }),
      );
      setState({ busy: true, note: "Marking…", error: null });
      await unwrap(
        api.POST("/api/attempts/{attempt_id}/sub-questions/{sub_question_id}/mark", {
          params: { path: { attempt_id: attemptId, sub_question_id: subId } },
        }),
      );
      const done = await waitForMarking();
      if (done?.marking_status === "failed") {
        setState({
          busy: false,
          note: null,
          error: done.failure_message ?? "This answer couldn't be marked. Please try again.",
        });
      } else {
        setState({ busy: false, note: null, error: null });
        setOpen(false);
      }
      await onChanged();
    } catch (err) {
      setState({
        busy: false,
        note: null,
        error: message(err, "Couldn't mark your rewrite. Please try again."),
      });
      await onChanged().catch(() => undefined);
    }
  }

  if (!open) {
    return (
      <div className="results-rewrite-open">
        <button type="button" className={`btn ${fullMarks ? "quiet" : "ghost"}`} onClick={() => setOpen(true)}>
          Rewrite and mark again →
        </button>
      </div>
    );
  }

  const changed = body.trim() !== "" && body !== answer.body;
  const fieldId = `rewrite-${subId}`;
  return (
    <div className="results-rewrite">
      <div className="results-rewrite-head">
        <label htmlFor={fieldId}>
          Rewrite your answer
          <span className="visually-hidden"> ({sub.label})</span>
        </label>
        <span className="results-muted">
          {unmarkedDraft ? `Version ${answer.version}, not marked yet` : `Will be version ${answer.version + 1}`}
        </span>
      </div>
      <textarea
        id={fieldId}
        spellCheck={false}
        autoCorrect="off"
        autoCapitalize="off"
        maxLength={3000}
        value={body}
        readOnly={state.busy}
        onChange={(e) => setBody(e.target.value)}
      />
      <div className="results-actions">
        <button
          type="button"
          className="btn pen"
          disabled={state.busy || !(changed || unmarkedDraft)}
          onClick={markAgain}
        >
          {TICK_ICON}
          {state.busy ? (state.note ?? "Marking…") : "Mark again"}
        </button>
        {!state.busy && (
          <button
            type="button"
            className="btn quiet"
            onClick={() => {
              setBody(answer.body);
              setOpen(false);
            }}
          >
            Cancel
          </button>
        )}
        <span className="results-muted">Your earlier versions stay in your history.</span>
      </div>
      {state.error && (
        <p className="form-error" role="alert">
          {state.error}
        </p>
      )}
    </div>
  );
}
