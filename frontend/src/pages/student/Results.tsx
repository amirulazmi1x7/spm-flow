// Results for one attempt, one question at a time (/student/attempts/:id/results?q=2).
//
// - Left: marks per question. Right: each sub-question's marks and its scheme points:
//   hit (green border: the student's quote and the scheme wording), close (yellow: why,
//   and what the scheme expects), miss (red: the hint first; the full point only on request).
// - "Rewrite and mark again" saves a new version, marks it and shows the new result.
//   Earlier versions stay in the history.
// - Shows the latest *marked* version of each answer: a rewrite that isn't marked yet
//   stays in the rewrite box.
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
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

export default function Results() {
  const { attemptId: idParam } = useParams();
  const attemptId = Number(idParam);
  const [params, setParams] = useSearchParams();

  const [load, setLoad] = useState<
    { status: "loading" } | { status: "error"; message: string } | { status: "ok"; attempt: Attempt; paper: Paper }
  >({ status: "loading" });

  const reloadAttempt = useCallback(async () => {
    const attempt = await unwrap(
      api.GET("/api/attempts/{attempt_id}", { params: { path: { attempt_id: attemptId } } }),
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
          api.GET("/api/attempts/{attempt_id}", { params: { path: { attempt_id: attemptId } } }),
        );
        const paper = await unwrap(
          api.GET("/api/papers/{paper_id}", { params: { path: { paper_id: attempt.paper.id } } }),
        );
        if (!cancelled) setLoad({ status: "ok", attempt, paper });
      } catch (err) {
        if (!cancelled) setLoad({ status: "error", message: message(err, "Couldn't load your results.") });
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

  if (load.status === "loading") return <FullPageMessage>Loading your results…</FullPageMessage>;
  if (load.status === "error") {
    return (
      <div className="card empty">
        <p role="alert">{load.message}</p>
        <Link className="btn quiet" to="/student">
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

  return (
    <>
      <div className="crumbs">
        <Link to="/student">Papers</Link> › {paper.source} {paper.year} ›{" "}
        <Link to={`/student/attempts/${attempt.id}`}>Practice</Link> › Results
      </div>
      <div className="spread">
        <div>
          <h1>
            {paper.source} {paper.year} · {paper.paper_code}, Section {paper.section}
          </h1>
          <p className="sub" style={{ margin: 0 }}>
            Marked against the published answer scheme · {p.marked} of {p.markable} written answers marked
          </p>
        </div>
        <div style={{ textAlign: "right" }}>
          <div className="mark-big">
            {p.marks_awarded}{" "}
            <span className="muted" style={{ fontSize: 16 }}>
              / {p.marks_marked} marked
            </span>
          </div>
          {notMarkedMarks > 0 && (
            <div className="tiny muted">
              {notMarkedMarks} mark{notMarkedMarks === 1 ? " is" : "s are"} for drawings, tables or graphs (not marked)
            </div>
          )}
        </div>
      </div>

      <div className="warnbox" style={{ margin: "16px 0" }}>
        Marks follow the answer scheme. Real SPM examiners can differ. If you think you earned a point, request a
        teacher review on that point.
      </div>

      <div className="grid results-grid">
        <nav className="card results-nav" aria-label="Questions">
          <table className="list small">
            <tbody>
              {questions.map((q, i) => (
                <tr key={q.id} className={i === index ? "on" : undefined}>
                  <td>
                    <button type="button" className="linkish" onClick={() => setParams({ q: String(q.number) })}>
                      {i === index ? <b>Question {q.number}</b> : `Question ${q.number}`}
                    </button>
                  </td>
                  <td style={{ textAlign: "right" }}>{totals[i].of > 0 ? `${totals[i].got} / ${totals[i].of}` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <Link className="btn sm quiet" style={{ width: "100%", justifyContent: "center", marginTop: 10 }} to={`/student/attempts/${attempt.id}`}>
            ← Back to practice
          </Link>
          <Link className="btn sm" style={{ width: "100%", justifyContent: "center", marginTop: 8 }} to={`/student/attempts/${attempt.id}/summary`}>
            Practice summary →
          </Link>
        </nav>

        <div className="card">
          {question ? (
            <>
              <div className="spread">
                <h2 style={{ margin: 0 }}>Question {question.number}</h2>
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
        </div>
      </div>
    </>
  );
}

// --- one sub-question ---------------------------------------------------------------------------

interface SubResultProps {
  attemptId: number;
  sub: SubQuestion;
  answer: AnswerOut | undefined;
  readOnly: boolean;
  focus: boolean; // opened from "See feedback" for this sub-question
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
    unwrap(api.GET("/api/answers/{answer_id}/result", { params: { path: { answer_id: marked.answerId } } }))
      .then((r) => !cancelled && setResult({ status: "ok", result: r }))
      .catch((err: unknown) => {
        if (!cancelled) setResult({ status: "error", message: message(err, "Couldn't load this result.") });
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
        () => document.getElementById(`sub-${sub.id}`)?.scrollIntoView({ block: "start", behavior: "smooth" }),
        300,
      );
      return () => window.clearTimeout(t);
    }
  }, [focus, ready, sub.id]);

  const heading = (
    <div className="spread">
      <h3>
        {sub.label} {sub.prompt}
      </h3>
      <b className="nowrap">{marked ? `${marked.marks} / ${sub.marks}` : `— / ${sub.marks}`}</b>
    </div>
  );

  if (!sub.markable) {
    return (
      <div className="sub-q" id={`sub-${sub.id}`}>
        {heading}
        <p className="small muted">Not marked by the app ({sub.answer_type}). Compare your work with the scheme yourself.</p>
      </div>
    );
  }

  if (!marked) {
    const status = answer?.marking_status;
    return (
      <div className="sub-q" id={`sub-${sub.id}`}>
        {heading}
        <p className="small muted">
          {status === "queued" || status === "marking"
            ? "Still being marked. Check back in a moment."
            : status === "failed"
              ? "This answer couldn't be marked. Try Mark again on the practice screen."
              : answer?.body.trim()
                ? "Not marked yet."
                : "Not answered."}{" "}
          <Link to={`/student/attempts/${attemptId}`}>Go to practice</Link>
        </p>
      </div>
    );
  }

  return (
    <div className="sub-q" id={`sub-${sub.id}`}>
      {heading}
      {result.status === "loading" && <p className="small muted">Loading…</p>}
      {result.status === "error" && (
        <p className="form-error" role="alert">
          {result.message}
        </p>
      )}
      {result.status === "ok" && (
        <>
          <RuleLine result={result.result} />
          {result.result.points.map((pt) => (
            <PointRow key={pt.verdict_id} point={pt} answerId={result.result.answer_id} />
          ))}
          <details className="your-answer">
            <summary className="tiny muted">Your answer (version {result.result.version})</summary>
            <p className="small">{result.result.body}</p>
          </details>
        </>
      )}
      {!readOnly && answer && (
        <Rewrite
          key={answer.answer_id}
          attemptId={attemptId}
          subId={sub.id}
          answer={answer}
          fullMarks={marked.marks >= sub.marks}
          onChanged={onChanged}
        />
      )}
    </div>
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
  return <p className="tiny muted" style={{ margin: "0 0 8px" }}>{text[0].toUpperCase() + text.slice(1)}</p>;
}

// --- one scheme point -----------------------------------------------------------------------------


function PointRow({ point, answerId }: { point: Point; answerId: number }) {
  // The border colour shows the verdict; this label says it for screen readers.
  const verdictLabel = point.verdict === "hit" ? "Correct:" : point.verdict === "close" ? "Close:" : "Not awarded:";
  const title =
    point.verdict === "hit"
      ? point.awarded
        ? ""
        : "correct, but not counted"
      : ISSUE_TITLE[point.issue] || (point.verdict === "close" ? "close, not awarded" : "not awarded");
  const teacherAwarded = point.counted && !point.awarded;

  return (
    <div className={`point ${point.verdict}`}>
      <div>
        <span className="visually-hidden">{verdictLabel} </span>
        <b>
          {point.code}
          {point.verdict === "hit" && point.expected ? ` ${point.expected}` : ""}
          {title ? ` · ${title}` : ""}
        </b>
        {point.quote && (
          <>
            {" "}
            · you wrote <span className="quote">{point.quote}</span>
          </>
        )}
        {teacherAwarded && <span className="pill ok" style={{ marginLeft: 8 }}>Awarded by a teacher</span>}
      </div>

      {/* On a miss the reason can give the answer away, so MissHint shows it only after the reveal. */}
      {point.verdict === "close" && <div className="scheme">{point.reason}</div>}
      {point.verdict === "close" && point.intended_term && (
        <div className="scheme">
          It is spelled <span className="expect">{point.intended_term}</span>.
        </div>
      )}
      {point.verdict === "close" && point.expected && (
        <div className="scheme">
          The scheme expects: <span className="expect">"{point.expected}"</span>
        </div>
      )}
      {point.verdict === "miss" && <MissHint point={point} />}
      {point.note && <div className="scheme">{point.note}</div>}
      {point.textbook_pages.length > 0 && (
        <div className="scheme">
          Related textbook pages:{" "}
          {point.textbook_pages.map((pg, i) => (
            <span key={`${pg.form}-${pg.printed_page}`}>
              {i > 0 && ", "}
              <a href={`/api/textbook/${pg.form}/pages/${pg.printed_page}`} target="_blank" rel="noreferrer">
                Form {pg.form} p. {pg.printed_page}
              </a>
            </span>
          ))}
        </div>
      )}
      {point.review && <ReviewLine review={point.review} />}
      <div className="row" style={{ marginTop: 8 }}>
        <Link className="btn sm ghost" to={`/student/answers/${answerId}/points/${point.verdict_id}`}>
          Explain + textbook
        </Link>
        {!point.counted && !point.review && (
          <Link className="btn sm quiet" to={`/student/answers/${answerId}/points/${point.verdict_id}?review=1`}>
            Request teacher review
          </Link>
        )}
      </div>
    </div>
  );
}

function MissHint({ point }: { point: Point }) {
  const [reveal, setReveal] = useState<
    { status: "hidden" } | { status: "loading" } | { status: "error"; message: string } | { status: "ok"; text: string; alternatives: string[] }
  >({ status: "hidden" });

  async function show() {
    setReveal({ status: "loading" });
    try {
      const sp = await unwrap(
        api.GET("/api/verdicts/{verdict_id}/scheme-point", { params: { path: { verdict_id: point.verdict_id } } }),
      );
      setReveal({ status: "ok", text: sp.text, alternatives: sp.alternatives });
    } catch (err) {
      setReveal({ status: "error", message: message(err, "Couldn't load the scheme point.") });
    }
  }

  return (
    <div className="scheme">
      {point.hint && <>Hint: {point.hint} </>}
      {reveal.status === "hidden" && (
        <button type="button" className="linkish" onClick={show}>
          Show the scheme point
        </button>
      )}
      {reveal.status === "loading" && <span>Loading…</span>}
      {reveal.status === "error" && <span className="flag">{reveal.message}</span>}
      {reveal.status === "ok" && (
        <div style={{ marginTop: 4 }}>
          {point.reason && <div>{point.reason}</div>}
          Scheme point: <span className="expect">"{reveal.text}"</span>
          {reveal.alternatives.length > 0 && <> · also accepted: {reveal.alternatives.map((a) => `"${a}"`).join(", ")}</>}
        </div>
      )}
    </div>
  );
}

function ReviewLine({ review }: { review: NonNullable<Point["review"]> }) {
  const label =
    review.status === "waiting" ? "Teacher review requested" : review.status === "awarded" ? "Teacher awarded the point" : "Teacher kept the mark";
  return (
    <div className="scheme" style={{ marginTop: 6 }}>
      <span className={`pill ${review.status === "awarded" ? "ok" : review.status === "kept" ? "" : "info"}`}>{label}</span>
      {review.teacher_comment && <> · "{review.teacher_comment}"</>}
    </div>
  );
}

// --- rewrite and mark again -------------------------------------------------------------------------

interface RewriteProps {
  attemptId: number;
  subId: number;
  answer: AnswerOut;
  fullMarks: boolean;
  onChanged: () => Promise<Attempt>;
}

function Rewrite({ attemptId, subId, answer, fullMarks, onChanged }: RewriteProps) {
  const unmarkedDraft = answer.marking_status === "draft";
  const [open, setOpen] = useState(unmarkedDraft);
  const [body, setBody] = useState(answer.body);
  const [state, setState] = useState<{ busy: boolean; note: string | null; error: string | null }>({
    busy: false,
    note: null,
    error: null,
  });

  async function waitForMarking() {
    const started = Date.now();
    for (;;) {
      await new Promise((r) => setTimeout(r, Date.now() - started < 5000 ? 1000 : 2000));
      const status = await unwrap(
        api.GET("/api/attempts/{attempt_id}/status", { params: { path: { attempt_id: attemptId } } }),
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
        setState({ busy: false, note: null, error: done.failure_message ?? "This answer couldn't be marked. Please try again." });
      } else {
        setState({ busy: false, note: null, error: null });
        setOpen(false);
      }
      await onChanged();
    } catch (err) {
      setState({ busy: false, note: null, error: message(err, "Couldn't mark your rewrite. Please try again.") });
      await onChanged().catch(() => undefined);
    }
  }

  if (!open) {
    return (
      <div className="row" style={{ marginTop: 10 }}>
        <button type="button" className={`btn sm ${fullMarks ? "quiet" : "ghost"}`} onClick={() => setOpen(true)}>
          Rewrite and mark again
        </button>
      </div>
    );
  }

  const changed = body.trim() !== "" && body !== answer.body;
  return (
    <div className="answer-block rewrite">
      <div className="spread">
        <b className="small">Rewrite your answer</b>
        <span className="tiny muted">
          {unmarkedDraft ? `Version ${answer.version}, not marked yet` : `Will be version ${answer.version + 1}`}
        </span>
      </div>
      <textarea
        spellCheck={false}
        autoCorrect="off"
        autoCapitalize="off"
        maxLength={3000}
        value={body}
        readOnly={state.busy}
        aria-label="Rewrite your answer"
        onChange={(e) => setBody(e.target.value)}
      />
      <div className="row" style={{ marginTop: 8 }}>
        <button type="button" className="btn sm" disabled={state.busy || !(changed || unmarkedDraft)} onClick={markAgain}>
          {state.busy ? state.note ?? "Marking…" : "Mark again"}
        </button>
        {!state.busy && (
          <button
            type="button"
            className="btn sm quiet"
            onClick={() => {
              setBody(answer.body);
              setOpen(false);
            }}
          >
            Cancel
          </button>
        )}
        <span className="tiny muted">Your earlier versions stay in your history.</span>
      </div>
      {state.error && (
        <p className="form-error" role="alert" style={{ marginTop: 8 }}>
          {state.error}
        </p>
      )}
    </div>
  );
}
