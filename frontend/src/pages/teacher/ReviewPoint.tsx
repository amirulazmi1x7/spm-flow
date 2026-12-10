// Review a point (spec: docs/plans/teacher-review.md, screen 10). Left: the student's answer with
// quotes highlighted, their reason, and the AI's marking of every point. Right: the textbook passages
// and the decision (keep or award, with a comment), or the decision once made.
// Route: /teacher/reviews/:reviewId
import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, useParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { AnswerHighlight } from "../../components/AnswerHighlight";
import { VerdictMark } from "../../components/pen/VerdictMark";
import { passageBody } from "../../components/passage";
import { REVIEW_STATUS } from "../../components/reviewStatus";
import { shortDate, utc } from "../../components/time";
import { pointName } from "./labels";

type Detail = Schemas["ReviewDetail"];
type Next = { status: "loading" } | { status: "found"; id: number } | { status: "none" };

const COMMENT_MAX = 1000;
const WORDING_MAX = 500;
const NOT_FOUND = "This review request was not found.";

function message(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

export default function ReviewPointRoute() {
  const { reviewId } = useParams();
  // A new request is a fresh page: form, notices and the next-request lookup start over.
  return <ReviewPoint key={reviewId} reviewId={Number(reviewId)} />;
}

function ReviewPoint({ reviewId }: { reviewId: number }) {
  const [load, setLoad] = useState<{ status: "loading" } | { status: "error"; message: string } | { status: "ok"; detail: Detail }>({
    status: "loading",
  });
  // Set only when this teacher saved a decision here (or found it already decided on saving).
  const [saved, setSaved] = useState<{ wordingSent: boolean; next: Next | null; conflict: string | null } | null>(null);

  useEffect(() => {
    let cancelled = false;
    if (!Number.isInteger(reviewId) || reviewId <= 0) {
      setLoad({ status: "error", message: NOT_FOUND });
      return;
    }
    unwrap(api.GET("/api/teacher/review-requests/{request_id}", { params: { path: { request_id: reviewId } } }))
      .then((detail) => !cancelled && setLoad({ status: "ok", detail }))
      .catch((err) => !cancelled && setLoad({ status: "error", message: message(err, "Couldn't load this request.") }));
    return () => {
      cancelled = true;
    };
  }, [reviewId]);

  const quotes = useMemo(
    () => (load.status === "ok" ? load.detail.points.map((p) => ({ quote: p.quote, current: p.is_reviewed_point })) : []),
    [load],
  );

  async function onDecided(detail: Detail, wordingSent: boolean) {
    setLoad({ status: "ok", detail });
    setSaved({ wordingSent, next: { status: "loading" }, conflict: null });
    let next: Next = { status: "none" };
    try {
      const waiting = await unwrap(api.GET("/api/teacher/review-requests", { params: { query: { status: "waiting" } } }));
      const found = waiting.find((w) => w.id !== detail.id);
      if (found) next = { status: "found", id: found.id };
    } catch {
      // No next link; "Back to queue" is always there.
    }
    setSaved((s) => (s ? { ...s, next } : s));
  }

  /** 409: someone decided first. Throws if the reload fails (the form keeps the message). */
  async function onAlreadyDecided(serverMessage: string) {
    const detail = await unwrap(api.GET("/api/teacher/review-requests/{request_id}", { params: { path: { request_id: reviewId } } }));
    setLoad({ status: "ok", detail });
    setSaved({ wordingSent: false, next: null, conflict: serverMessage });
  }

  if (load.status === "loading") return <FullPageMessage>Loading this request…</FullPageMessage>;
  if (load.status === "error") {
    return (
      <div className="card empty">
        <p role="alert">{load.message}</p>
        <Link className="btn quiet" to="/teacher">
          Back to queue
        </Link>
      </div>
    );
  }

  const d = load.detail;
  const sub = d.sub_question;
  const reviewed = d.points.find((p) => p.is_reviewed_point);
  const rule = sub.rule_type === "any_n" ? `any ${sub.rule_n} of ${d.points.length} points` : "all points";
  const name = pointName(d.point);

  return (
    <div className="teacher-review staff-page">
      <div className="crumbs">
        <Link to="/teacher">Review requests</Link> › {name}
      </div>
      <p className="staff-kicker">Review · {name}</p>
      <h1 className="staff-question prompt">{sub.prompt}</h1>
      <p className="staff-meta">
        {sub.marks} marks, {rule} · Student currently has {d.answer_marks_awarded ?? 0} / {sub.marks}
      </p>

      <div className="grid g2">
        <div>
          <section className="card" aria-labelledby="student-answer">
            <h2 id="student-answer">Student's answer</h2>
            <AnswerHighlight body={d.answer_body} quotes={quotes} />
          </section>

          <section className="card" aria-labelledby="student-reason">
            <h2 id="student-reason">Student's reason</h2>
            <blockquote>{d.reason}</blockquote>
          </section>

          <section className="card" aria-labelledby="ai-marking">
            <h2 id="ai-marking">AI's marking</h2>
            <ol className="review-points">
              {d.points.map((p) => (
                <li
                  key={p.code}
                  className={`point${p.is_reviewed_point ? " this" : ""}`}
                  aria-current={p.is_reviewed_point ? "true" : undefined}
                >
                  {p.verdict ? <VerdictMark mark={p.verdict} size={22} /> : <span className="vm-none" aria-hidden="true" />}
                  <div className="point-body">
                    <div>
                      <b>{p.code}</b> {p.text}
                      {p.counted && !p.awarded && <span className="pill ok" style={{ marginLeft: 6 }}>Awarded by teacher</span>}
                      {p.is_reviewed_point && <span className="staff-this">This request</span>}
                    </div>
                    {p.quote && <div className="small">Quote: “{p.quote}”</div>}
                    <div className="point-why">
                      {p.verdict ? VERDICT_WORD[p.verdict] : "Not marked"}
                      {p.reason && <> · {p.reason}</>}
                    </div>
                  </div>
                </li>
              ))}
            </ol>
          </section>
        </div>

        <div>
          {d.status === "waiting" ? (
            <DecisionForm detail={d} quote={reviewed?.quote ?? null} onDecided={onDecided} onAlreadyDecided={onAlreadyDecided} />
          ) : (
            <DecidedView detail={d} saved={saved} />
          )}

          <section className="card" aria-labelledby="passages">
            <h2 id="passages">Textbook passages linked to this point</h2>
            {d.passages.length === 0 ? (
              <p className="small muted">No textbook passages are linked to this point.</p>
            ) : (
              d.passages.map((p) => (
                <div key={p.chunk_id} className="passage">
                  <p className="small">{passageBody(p.content)}</p>
                  <p className="tiny muted">
                    Biology Form {p.form} · {p.page_end > p.page_start ? `pp. ${p.page_start}–${p.page_end}` : `p. ${p.page_start}`}
                  </p>
                </div>
              ))
            )}
          </section>
        </div>
      </div>
    </div>
  );
}


const VERDICT_WORD = { hit: "Correct", close: "Close", miss: "Not awarded" } as const;
// --- the decision --------------------------------------------------------------------------------

function DecisionForm({
  detail,
  quote,
  onDecided,
  onAlreadyDecided,
}: {
  detail: Detail;
  quote: string | null;
  onDecided: (detail: Detail, wordingSent: boolean) => void;
  onAlreadyDecided: (message: string) => Promise<void>;
}) {
  const [decision, setDecision] = useState<"keep" | "award" | null>(null);
  const [comment, setComment] = useState("");
  const [suggest, setSuggest] = useState(false);
  const [wording, setWording] = useState<string | null>(null); // filled the first time the box is ticked
  const [saving, setSaving] = useState(false);
  const [gone, setGone] = useState(false); // 404 on save: the request no longer exists
  const [error, setError] = useState<string | null>(null);

  const sendWording = decision === "award" && suggest;
  const ready = decision !== null && comment.trim() !== "" && (!sendWording || (wording ?? "").trim() !== "");

  function tick(checked: boolean) {
    setSuggest(checked);
    if (checked && wording === null) setWording((quote ?? "").slice(0, WORDING_MAX));
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    if (!ready || saving || gone || decision === null) return;
    setSaving(true);
    setError(null);
    try {
      const body = {
        decision,
        comment: comment.trim(),
        ...(sendWording ? { suggested_wording: (wording ?? "").trim() } : {}),
      };
      const res = await unwrap(
        api.POST("/api/teacher/review-requests/{request_id}/decision", { params: { path: { request_id: detail.id } }, body }),
      );
      onDecided(res, sendWording);
      return; // the form is gone
    } catch (err) {
      if (err instanceof ApiError && err.code === "already_decided") {
        try {
          await onAlreadyDecided(err.message);
          return;
        } catch {
          setError(err.message);
        }
      } else if (err instanceof ApiError && err.status === 404) {
        setError(err.message);
        setGone(true);
      } else if (err instanceof ApiError && err.status === 422) {
        setError(`Check the comment (up to ${COMMENT_MAX} characters) and the wording (up to ${WORDING_MAX}).`);
      } else {
        setError("Couldn't save your decision. Try again in a minute.");
      }
      setSaving(false);
    }
  }

  return (
    <section className="card staff-decide" aria-labelledby="decision">
      <h2 id="decision">Your decision on {detail.point.code}</h2>
      <form onSubmit={save}>
        <fieldset className="choices">
          <legend className="visually-hidden">Decision</legend>
          <label>
            <input type="radio" name="decision" value="keep" checked={decision === "keep"} onChange={() => setDecision("keep")} /> Keep
            the AI's mark (not awarded)
          </label>
          <label>
            <input type="radio" name="decision" value="award" checked={decision === "award"} onChange={() => setDecision("award")} />{" "}
            Award the point
          </label>
        </fieldset>

        <label className="field" htmlFor="decision-comment">
          Comment to the student
        </label>
        <textarea
          id="decision-comment"
          rows={4}
          maxLength={COMMENT_MAX}
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          aria-describedby="decision-comment-help"
        />
        <p id="decision-comment-help" className="small muted">
          The student sees this on their point and in My review requests.
        </p>

        {decision === "award" && (
          <div className="wording">
            <label>
              <input type="checkbox" checked={suggest} onChange={(e) => tick(e.target.checked)} /> Also suggest this wording for this
              point (sent to an admin)
            </label>
            {suggest && (
              <>
                <label className="field" htmlFor="decision-wording">
                  Wording
                </label>
                <textarea
                  id="decision-wording"
                  rows={2}
                  maxLength={WORDING_MAX}
                  value={wording ?? ""}
                  onChange={(e) => setWording(e.target.value)}
                  aria-describedby="decision-wording-help"
                />
                <p id="decision-wording-help" className="small muted">
                  An admin approves it before the marker uses it.
                </p>
              </>
            )}
          </div>
        )}

        {error && (
          <p className="flag" role="alert">
            {error}
          </p>
        )}
        <div className="row">
          <button type="submit" className="btn pen" disabled={!ready || saving || gone}>
            {saving ? "Saving…" : "Save decision"}
          </button>
          <Link className="btn textlink" to="/teacher">
            Back
          </Link>
        </div>
      </form>
    </section>
  );
}

function DecidedView({
  detail,
  saved,
}: {
  detail: Detail;
  saved: { wordingSent: boolean; next: Next | null; conflict: string | null } | null;
}) {
  const status = REVIEW_STATUS[detail.status];
  const statusLine = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (saved) statusLine.current?.focus();
  }, [saved]);

  return (
    <section className="card" aria-labelledby="decision">
      <h2 id="decision">Decision on {detail.point.code}</h2>
      {saved?.conflict && (
        <p className="flag" role="alert">
          {saved.conflict}
        </p>
      )}
      <p ref={statusLine} role="status" tabIndex={-1}>
        <span className={status.pill}>{status.label}</span>
        {detail.decided_at && <> on {shortDate(utc(detail.decided_at))}</>}
      </p>
      {detail.teacher_comment && (
        <>
          <p className="small" style={{ marginBottom: 4 }}>
            Comment to the student:
          </p>
          <blockquote>{detail.teacher_comment}</blockquote>
        </>
      )}
      <p className="small">
        Marks now: {detail.answer_marks_awarded ?? 0} / {detail.sub_question.marks}
      </p>
      {saved?.wordingSent && <p className="small">Wording sent to an admin for approval.</p>}
      <div className="row">
        {saved?.next?.status === "found" && (
          <Link className="btn pen" to={`/teacher/reviews/${saved.next.id}`}>
            Next waiting request
          </Link>
        )}
        {saved?.next?.status === "none" && <span className="small muted">No more waiting requests.</span>}
        <Link className="btn textlink" to="/teacher">
          Back to queue
        </Link>
      </div>
    </section>
  );
}
