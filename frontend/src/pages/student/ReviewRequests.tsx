// My review requests (spec: docs/plans/review-requests.md): every point the student asked a teacher
// to review, newest first. Each row opens that point's detail page, which shows the decision.
// Route: /student/reviews
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { Arrow } from "../../components/Arrow";
import { delay, useReveal } from "../../components/motion/useReveal";
import { REVIEW_STATUS } from "../../components/reviewStatus";
import { shortDate, shortDateTime, utc } from "../../components/time";

type Request = Schemas["ReviewRequestOut"];

export default function ReviewRequests() {
  const [load, setLoad] = useState<
    { status: "loading" } | { status: "error"; message: string } | { status: "ok"; requests: Request[] }
  >({
    status: "loading",
  });
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    unwrap(api.GET("/api/me/review-requests"))
      .then((requests) => !cancelled && setLoad({ status: "ok", requests }))
      .catch(
        (err) =>
          !cancelled &&
          setLoad({
            status: "error",
            message: err instanceof ApiError ? err.message : "Couldn't load your review requests.",
          }),
      );
    return () => {
      cancelled = true;
    };
  }, []);

  useReveal(rootRef, load.status === "ok");

  if (load.status === "loading") return <FullPageMessage>Loading your review requests…</FullPageMessage>;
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

  return (
    <div className="reviews" ref={rootRef}>
      <section className="prog-hero rv-hero">
        <div className="prog-hero-text">
          <h1 className="prog-title">My review requests</h1>
          <p className="rv-sub">A teacher decides each one. Your mark changes only if they award the point.</p>
        </div>
      </section>

      {load.requests.length === 0 ? (
        <section className="prog-section">
          <p className="prog-empty">
            You haven't asked for a review yet. Open a point on your results and choose <b>Request teacher review</b>.
          </p>
          <Link className="btn" to="/student/biology">
            Go to papers <Arrow />
          </Link>
        </section>
      ) : (
        <ul className="rv-list">
          {load.requests.map((r, i) => (
            <Row key={r.id} request={r} index={i} />
          ))}
        </ul>
      )}
    </div>
  );
}

function Row({ request: r, index }: { request: Request; index: number }) {
  const p = r.point;
  const status = REVIEW_STATUS[r.status];
  return (
    <li className="rv-row" data-reveal="" style={delay(Math.min(index, 6) * 70)}>
      <div className="rv-row-head">
        <Link className="rv-point" to={`/student/answers/${p.answer_id}/points/${r.verdict_id}`}>
          {p.paper.source} {p.paper.year} · {p.question_number}
          {p.sub_question_label} {p.code}
        </Link>
        <span className={status.pill}>{status.label}</span>
      </div>
      <p className="rv-reason">
        <span className="visually-hidden">Your reason: </span>
        {r.reason}
      </p>
      {r.teacher_comment && (
        <p className="rv-comment">
          <span className="visually-hidden">Teacher's comment: </span>
          {r.teacher_comment}
        </p>
      )}
      <p className="rv-date">
        Sent {shortDateTime(utc(r.created_at))}
        {r.decided_at && <> · Decided {shortDate(utc(r.decided_at))}</>}
      </p>
    </li>
  );
}
