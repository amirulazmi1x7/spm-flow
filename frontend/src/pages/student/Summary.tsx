// Practice summary (spec: docs/plans/practice-summary.md), one column, top to bottom:
// header → points by chapter → suggested focus → wording to practise → disclaimer.
// "My progress" shows all practice (GET /me/summary); /student/attempts/:id/summary shows one
// attempt (GET /attempts/{id}/summary, plus GET /attempts/{id} for the paper's name).
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { issueLabel } from "./issues";

type Summary = Schemas["PracticeSummary"];
type Topic = Schemas["TopicResult"];

const FOCUS_BELOW = 0.7;

function ratio(t: Topic): number {
  return t.first_try.total > 0 ? t.first_try.earned / t.first_try.total : 0;
}

function barClass(r: number): string {
  return r >= 0.7 ? "ok" : r >= 0.5 ? "warn" : "bad";
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

export default function SummaryPage({ scope }: { scope: "attempt" | "all" }) {
  const { attemptId: idParam } = useParams();
  const attemptId = Number(idParam);
  const [load, setLoad] = useState<
    | { status: "loading" }
    | { status: "error"; message: string }
    | { status: "ok"; summary: Summary; paperName: string | null }
  >({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    setLoad({ status: "loading" });
    (async () => {
      try {
        if (scope === "all") {
          const summary = await unwrap(api.GET("/api/me/summary"));
          if (!cancelled) setLoad({ status: "ok", summary, paperName: null });
          return;
        }
        if (!Number.isInteger(attemptId) || attemptId <= 0) throw new ApiError(404, "not_found", "Attempt not found.");
        const path = { params: { path: { attempt_id: attemptId } } };
        const [summary, attempt] = await Promise.all([
          unwrap(api.GET("/api/attempts/{attempt_id}/summary", path)),
          unwrap(api.GET("/api/attempts/{attempt_id}", path)),
        ]);
        if (!cancelled) {
          setLoad({ status: "ok", summary, paperName: `${attempt.paper.source} ${attempt.paper.year}` });
        }
      } catch (err) {
        if (!cancelled) {
          setLoad({ status: "error", message: err instanceof ApiError ? err.message : "Couldn't load your summary." });
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [scope, attemptId]);

  if (load.status === "loading") return <FullPageMessage>Loading your summary…</FullPageMessage>;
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

  const { summary, paperName } = load;
  const topics = summary.topics;
  const focus = topics
    .filter((t) => t.enough_practice && ratio(t) < FOCUS_BELOW)
    .sort((a, b) => ratio(a) - ratio(b))
    .slice(0, 2);

  return (
    <div className="summary">
      {/* 1. Header */}
      {scope === "attempt" && (
        <div className="crumbs">
          <Link to="/student">Papers</Link> › {paperName} ›{" "}
          <Link to={`/student/attempts/${attemptId}/results`}>Results</Link> › Practice summary
        </div>
      )}
      <h1>Practice summary</h1>
      <p className="sub">
        {scope === "attempt" ? (
          <>
            {paperName} · <Link to="/student/progress">See all your practice</Link>
          </>
        ) : (
          "All your practice"
        )}
      </p>

      {topics.length === 0 ? (
        <div className="card empty">
          <p>Mark some answers to see your summary.</p>
          <Link className="btn" to="/student">
            Go to papers
          </Link>
        </div>
      ) : (
        <>
          {/* 2. Points by chapter */}
          <section className="card" aria-labelledby="by-chapter">
            <h2 id="by-chapter">Points by chapter</h2>
            <table className="list summary-table">
              <thead>
                <tr>
                  <th>Chapter</th>
                  <th style={{ width: "40%" }}>Points earned</th>
                  <th>Most common issue</th>
                </tr>
              </thead>
              <tbody>
                {topics.map((t) => (
                  <ChapterRow key={`${t.topic.form}-${t.topic.chapter}`} topic={t} />
                ))}
              </tbody>
            </table>
            <p className="tiny muted" style={{ marginBottom: 0 }}>
              Chapters are estimated from the textbook pages linked to each scheme point.
            </p>
          </section>

          {/* 3. Suggested focus */}
          {focus.length > 0 && (
            <section className="card" aria-labelledby="focus">
              <h2 id="focus">Suggested focus</h2>
              <ol className="small focus-list">
                {focus.map((t) => (
                  <li key={`${t.topic.form}-${t.topic.chapter}`}>
                    <b>{t.topic.chapter_title}</b> (Form {t.topic.form}): {t.first_try.earned} of {t.first_try.total} points
                    {t.common_issues[0] && <>, mostly {issueLabel(t.common_issues[0].issue).toLowerCase()}</>}.
                    {t.pages_to_read.length > 0 && (
                      <>
                        {" "}
                        Read{" "}
                        {t.pages_to_read.map((pg, i) => (
                          <span key={`${pg.form}-${pg.printed_page}`}>
                            {i > 0 && ", "}
                            <a href={`/api/textbook/${pg.form}/pages/${pg.printed_page}`} target="_blank" rel="noreferrer">
                              Form {pg.form} p. {pg.printed_page}
                            </a>
                          </span>
                        ))}
                      </>
                    )}
                  </li>
                ))}
              </ol>
            </section>
          )}

          {/* 4. Wording to practise */}
          {summary.wording_to_practise.length > 0 && (
            <section className="card" aria-labelledby="wording">
              <h2 id="wording">Wording to practise</h2>
              <table className="list small">
                <thead>
                  <tr>
                    <th>You wrote</th>
                    <th>Scheme expects</th>
                  </tr>
                </thead>
                <tbody>
                  {summary.wording_to_practise.map((w) => (
                    <tr key={w.you_wrote}>
                      <td className="muted">{w.you_wrote}</td>
                      <td>
                        <b>{w.scheme_expects}</b>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
        </>
      )}

      {/* 5. Disclaimer */}
      <div className="warnbox">{summary.disclaimer}</div>
      <Link className="btn" to="/student">
        Practise another paper
      </Link>
    </div>
  );
}

function ChapterRow({ topic: t }: { topic: Topic }) {
  const r = ratio(t);
  const issue = t.common_issues[0];
  return (
    <tr>
      <td>
        <b>{t.topic.chapter_title}</b>
        <br />
        <span className="tiny muted">
          Form {t.topic.form} · Chapter {t.topic.chapter}
        </span>
      </td>
      <td>
        {t.enough_practice ? (
          <>
            <div
              className={`bar ${barClass(r)}`}
              role="img"
              aria-label={`${t.first_try.earned} of ${t.first_try.total} points on first try`}
            >
              <i style={{ width: `${Math.round(r * 100)}%` }} />
            </div>
            <span className="small">
              {t.first_try.earned} of {t.first_try.total} points · {plural(t.paper_count, "paper")}
            </span>
          </>
        ) : (
          <>
            <span className="pill">Not enough practice yet</span>
            <br />
            <span className="small muted">{plural(t.first_try.total, "point")} so far</span>
          </>
        )}
        {t.after_feedback && (
          <div className="small muted">
            After feedback: {t.after_feedback.earned} of {t.after_feedback.total}
          </div>
        )}
      </td>
      <td className="small">{issue ? `${issueLabel(issue.issue)} (${issue.count})` : <span className="muted">—</span>}</td>
    </tr>
  );
}
