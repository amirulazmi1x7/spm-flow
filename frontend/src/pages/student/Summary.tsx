// My progress (DESIGN.md §5.7; plan: docs/plans/redesign-progress.md), one column:
// hero with the overall first-try score → one row per chapter, weakest first → wording to
// practise → the disclaimer line → "Practise another paper".
// /student/progress shows all practice (GET /me/summary); /student/attempts/:id/summary shows one
// paper (GET /attempts/{id}/summary, plus GET /attempts/{id} for the paper's name).
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { Arrow } from "../../components/Arrow";
import { delay, useReveal } from "../../components/motion/useReveal";
import { PenScore } from "../../components/pen/PenScore";

type Summary = Schemas["PracticeSummary"];
type Topic = Schemas["TopicResult"];

function ratio(t: Topic): number {
  return t.first_try.total > 0 ? t.first_try.earned / t.first_try.total : 0;
}

/** Weakest first; chapters without enough practice go last. */
function weakestFirst(a: Topic, b: Topic): number {
  if (a.enough_practice !== b.enough_practice) return a.enough_practice ? -1 : 1;
  return ratio(a) - ratio(b);
}

export default function SummaryPage({ scope }: { scope: "attempt" | "all" }) {
  const { attemptId: idParam } = useParams();
  const attemptId = Number(idParam);
  const rootRef = useRef<HTMLDivElement>(null);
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
          setLoad({ status: "error", message: err instanceof ApiError ? err.message : "Couldn't load your progress." });
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [scope, attemptId]);

  useReveal(rootRef, load.status === "ok");

  if (load.status === "loading") return <FullPageMessage>Loading your progress…</FullPageMessage>;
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

  const { summary, paperName } = load;
  const topics = [...summary.topics].sort(weakestFirst);
  const earned = topics.reduce((n, t) => n + t.first_try.earned, 0);
  const total = topics.reduce((n, t) => n + t.first_try.total, 0);
  const startHere = topics.find((t) => t.enough_practice && ratio(t) < 1);

  return (
    <div className="progress" ref={rootRef}>
      <section className="prog-hero">
        <div className="prog-hero-text">
          <p className="results-kicker">Biology{paperName && ` · ${paperName}`}</p>
          <h1 className="prog-title">My progress</h1>
          {scope === "attempt" && (
            <Link className="btn textlink sm" to="/student/progress">
              All your practice <Arrow />
            </Link>
          )}
        </div>
        {total > 0 && (
          <div className="prog-overall">
            <PenScore got={earned} of={total} size="xl" circled draw percent />
            <p>
              {earned} of {total} points
            </p>
          </div>
        )}
      </section>

      {topics.length === 0 ? (
        <section className="prog-section">
          <p className="prog-empty">Mark some answers to see your progress.</p>
          <Link className="btn" to="/student/biology">
            Go to papers <Arrow />
          </Link>
        </section>
      ) : (
        <>
          <section className="prog-section" aria-labelledby="by-chapter">
            <h2 id="by-chapter" className="prog-h2">
              By chapter
            </h2>
            <ul className="prog-rows">
              {topics.map((t, i) => (
                <ChapterRow
                  key={`${t.topic.form}-${t.topic.chapter}`}
                  topic={t}
                  startHere={t === startHere}
                  index={i}
                />
              ))}
            </ul>
          </section>

          {summary.wording_to_practise.length > 0 && (
            <section className="prog-section" aria-labelledby="wording">
              <h2 id="wording" className="prog-h2">
                Wording to practise
              </h2>
              <ul className="prog-wording">
                {summary.wording_to_practise.map((w) => (
                  <li key={w.you_wrote} data-reveal="">
                    <span className="prog-wrote">
                      <span className="visually-hidden">You wrote </span>
                      {w.you_wrote}
                    </span>
                    <Arrow />
                    <span className="prog-expects">
                      <span className="visually-hidden">, the scheme expects </span>
                      {w.scheme_expects}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}

      <footer className="prog-foot">
        <p>{summary.disclaimer}</p>
        <Link className="btn" to="/student/biology">
          Practise another paper <Arrow />
        </Link>
      </footer>
    </div>
  );
}

function ChapterRow({ topic: t, startHere, index }: { topic: Topic; startHere: boolean; index: number }) {
  const pct = Math.round(ratio(t) * 100);
  return (
    <li className={`prog-row${t.enough_practice ? "" : " low"}`} data-reveal="" style={delay(Math.min(index, 6) * 70)}>
      <div className="prog-row-head">
        <h3>
          {t.topic.chapter_title}
          {startHere && <span className="prog-start">start here</span>}
        </h3>
        {t.enough_practice ? (
          <PenScore got={t.first_try.earned} of={t.first_try.total} size="sm" />
        ) : (
          <span className="prog-low">Not enough practice yet</span>
        )}
      </div>
      {t.enough_practice ? (
        <div
          className="prog-bar"
          role="img"
          aria-label={`${t.first_try.earned} of ${t.first_try.total} points on first try`}
        >
          <i style={{ width: `${pct}%` }} />
        </div>
      ) : (
        <div className="prog-bar none" aria-hidden="true" />
      )}
    </li>
  );
}
