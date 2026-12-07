// My review requests (spec: docs/plans/review-requests.md): every point the student asked a teacher
// to review, newest first. Each row opens that point's detail page, which shows the decision.
// Route: /student/reviews
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { REVIEW_STATUS } from "../../components/reviewStatus";
import { shortDate, shortDateTime, utc } from "../../components/time";

type Request = Schemas["ReviewRequestOut"];

export default function ReviewRequests() {
  const [load, setLoad] = useState<{ status: "loading" } | { status: "error"; message: string } | { status: "ok"; requests: Request[] }>({
    status: "loading",
  });

  useEffect(() => {
    let cancelled = false;
    unwrap(api.GET("/api/me/review-requests"))
      .then((requests) => !cancelled && setLoad({ status: "ok", requests }))
      .catch(
        (err) =>
          !cancelled &&
          setLoad({ status: "error", message: err instanceof ApiError ? err.message : "Couldn't load your review requests." }),
      );
    return () => {
      cancelled = true;
    };
  }, []);

  if (load.status === "loading") return <FullPageMessage>Loading your review requests…</FullPageMessage>;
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

  return (
    <div className="reviews">
      <h1>My review requests</h1>
      <p className="sub">A teacher decides each one. Your mark changes only if they award the point.</p>

      {load.requests.length === 0 ? (
        <div className="card empty">
          <p>
            You haven't asked for a review yet. Open a point on your results and choose <b>Request teacher review</b>.
          </p>
          <Link className="btn" to="/student">
            Go to papers
          </Link>
        </div>
      ) : (
        <div className="card table-scroll">
          <table className="list review-list">
            <thead>
              <tr>
                <th scope="col">Point</th>
                <th scope="col">Your reason</th>
                <th scope="col">Status</th>
                <th scope="col">Teacher's comment</th>
                <th scope="col">Sent</th>
              </tr>
            </thead>
            <tbody>
              {load.requests.map((r) => (
                <Row key={r.id} request={r} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function Row({ request: r }: { request: Request }) {
  const p = r.point;
  const status = REVIEW_STATUS[r.status];
  return (
    <tr>
      <td>
        <Link to={`/student/answers/${p.answer_id}/points/${r.verdict_id}`}>
          {p.paper.source} {p.paper.year} · {p.question_number}
          {p.sub_question_label} {p.code}
        </Link>
      </td>
      <td className="small">{r.reason}</td>
      <td>
        <span className={status.pill}>{status.label}</span>
      </td>
      <td className="small">{r.teacher_comment ? `"${r.teacher_comment}"` : <span className="muted">—</span>}</td>
      <td className="small nowrap">
        {shortDateTime(utc(r.created_at))}
        {r.decided_at && (
          <div className="muted">Decided {shortDate(utc(r.decided_at))}</div>
        )}
      </td>
    </tr>
  );
}
