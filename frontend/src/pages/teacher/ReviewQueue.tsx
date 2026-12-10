// Review queue (spec: docs/plans/teacher-review.md, screen 9): every review request, split into
// Waiting (longest wait first) and Decided (latest first), with three counts on top.
// Route: /teacher (?tab=decided for the Decided tab)
import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { REVIEW_STATUS } from "../../components/reviewStatus";
import { shortDate, shortDateTime, utc } from "../../components/time";
import { VerdictMark } from "../../components/pen/VerdictMark";
import { aiVerdictLabel, pointName } from "./labels";

type Item = Schemas["ReviewQueueItem"];

const REASON_CUT = 100;
const MIN_DECIDED_FOR_RATE = 5;
const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

export default function ReviewQueue() {
  const [params] = useSearchParams();
  const tab = params.get("tab") === "decided" ? "decided" : "waiting";
  const [load, setLoad] = useState<{ status: "loading" } | { status: "error"; message: string } | { status: "ok"; items: Item[] }>({
    status: "loading",
  });

  useEffect(() => {
    let cancelled = false;
    unwrap(api.GET("/api/teacher/review-requests"))
      .then((items) => !cancelled && setLoad({ status: "ok", items }))
      .catch(
        (err) =>
          !cancelled &&
          setLoad({ status: "error", message: err instanceof ApiError ? err.message : "Couldn't load the review requests." }),
      );
    return () => {
      cancelled = true;
    };
  }, []);

  if (load.status === "loading") return <FullPageMessage>Loading review requests…</FullPageMessage>;
  if (load.status === "error") {
    return (
      <div className="card empty">
        <p role="alert">{load.message}</p>
      </div>
    );
  }

  const waiting = load.items
    .filter((i) => i.status === "waiting")
    .sort((a, b) => utc(a.created_at).getTime() - utc(b.created_at).getTime() || a.id - b.id);
  const decided = load.items
    .filter((i) => i.status !== "waiting" && i.decided_at)
    .sort((a, b) => utc(b.decided_at!).getTime() - utc(a.decided_at!).getTime() || b.id - a.id);
  const now = Date.now();
  const thisWeek = decided.filter((i) => now - utc(i.decided_at!).getTime() <= WEEK_MS).length;
  const awarded = decided.filter((i) => i.status === "awarded").length;

  return (
    <div className="teacher-review staff-read">
      <h1>Review requests</h1>
      <p className="sub">Students asked a teacher to check these points. You see only the answer attached to each request.</p>

      <ul className="staff-stats">
        <Stat value={String(waiting.length)} label="waiting" />
        <Stat value={String(thisWeek)} label="decided this week" />
        {decided.length >= MIN_DECIDED_FOR_RATE && (
          <Stat value={`${Math.round((100 * awarded) / decided.length)}%`} label="of decided requests awarded the point" />
        )}
      </ul>

      <nav className="subtabs" aria-label="Request status">
        <Link to="/teacher" className={tab === "waiting" ? "on" : undefined} aria-current={tab === "waiting" ? "page" : undefined}>
          Waiting ({waiting.length})
        </Link>
        <Link
          to="/teacher?tab=decided"
          className={tab === "decided" ? "on" : undefined}
          aria-current={tab === "decided" ? "page" : undefined}
        >
          Decided ({decided.length})
        </Link>
      </nav>

      {tab === "waiting" ? (
        waiting.length === 0 ? (
          <div className="card empty">
            <p>Nothing to review. New requests appear here.</p>
          </div>
        ) : (
          <QueueTable items={waiting} decided={false} />
        )
      ) : decided.length === 0 ? (
        <div className="card empty">
          <p>No decisions yet.</p>
        </div>
      ) : (
        <QueueTable items={decided} decided />
      )}
    </div>
  );
}

function Stat({ value, label }: { value: string; label: string }) {
  return (
    <li>
      <b>{value}</b> {label}
    </li>
  );
}

function QueueTable({ items, decided }: { items: Item[]; decided: boolean }) {
  return (
    <div className="card table-scroll">
      <table className="list queue-list">
        <caption className="visually-hidden">{decided ? "Decided requests" : "Waiting requests"}</caption>
        <thead>
          <tr>
            <th scope="col">{decided ? "Decided" : "Waiting since"}</th>
            <th scope="col">Paper and point</th>
            <th scope="col">{decided ? "Decision" : "AI verdict"}</th>
            <th scope="col">Student's reason</th>
            <th scope="col">
              <span className="visually-hidden">Open</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.id}>
              <td className="small nowrap">{decided ? shortDate(utc(i.decided_at!)) : shortDateTime(utc(i.created_at))}</td>
              <td>
                {/* The link covers the whole row (CSS ::after), so a click anywhere opens the request. */}
                <Link className="staff-rowlink" to={`/teacher/reviews/${i.id}`}>
                  <b>{pointName(i.point)}</b>
                </Link>
                {i.topic && <div className="tiny muted">{i.topic.chapter_title}</div>}
              </td>
              <td className="small">
                {decided ? (
                  <span className={REVIEW_STATUS[i.status].pill}>{REVIEW_STATUS[i.status].label}</span>
                ) : (
                  <span className="staff-verdict">
                    <VerdictMark mark={i.ai_verdict} size={20} />
                    {aiVerdictLabel(i)}
                  </span>
                )}
              </td>
              <td className="small">{i.reason.length > REASON_CUT ? `${i.reason.slice(0, REASON_CUT).trimEnd()}…` : i.reason}</td>
              <td>
                {/* A visual hint only: the row link above is the one link per row. */}
                <span className="btn sm" aria-hidden="true">
                  {decided ? "Open" : "Review"}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
