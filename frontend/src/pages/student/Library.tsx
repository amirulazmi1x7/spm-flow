// Paper library: published papers (GET /api/papers) next to my attempts
// (GET /api/attempts). A paper with an active attempt shows "Continue" and
// "Start fresh"; otherwise "Start". Both go to the practice screen.
import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";

type Paper = Schemas["PaperOut"];
type Attempt = Schemas["AttemptOut"];
type Load =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ok"; papers: Paper[]; attempts: Attempt[] };

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

export default function Library() {
  const navigate = useNavigate();
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [busyPaper, setBusyPaper] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([unwrap(api.GET("/api/papers")), unwrap(api.GET("/api/attempts"))])
      .then(([papers, attempts]) => !cancelled && setLoad({ status: "ok", papers, attempts }))
      .catch((err: unknown) => {
        if (!cancelled) setLoad({ status: "error", message: errorMessage(err, "Couldn't load the papers.") });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function open(paper: Paper, startFresh: boolean) {
    if (
      startFresh &&
      !window.confirm(
        `Start ${paper.source} ${paper.year} again with empty answers? Your current attempt is kept and stays readable.`,
      )
    ) {
      return;
    }
    setBusyPaper(paper.id);
    setActionError(null);
    try {
      const attempt = await unwrap(
        api.POST("/api/attempts", { body: { paper_id: paper.id, start_fresh: startFresh } }),
      );
      navigate(`/student/attempts/${attempt.id}`);
    } catch (err) {
      setActionError(errorMessage(err, "Couldn't open this paper. Please try again."));
      setBusyPaper(null);
    }
  }

  return (
    <>
      <h1>Trial papers</h1>
      <p className="sub">
        Paper 2, Section A. Answer in English. Your answers are marked point by point against each paper's answer
        scheme.
      </p>

      {load.status === "loading" && (
        <p className="sub" role="status">
          Loading papers…
        </p>
      )}
      {load.status === "error" && (
        <p className="form-error" role="alert">
          {load.message}
        </p>
      )}
      {actionError && (
        <p className="form-error" role="alert">
          {actionError}
        </p>
      )}
      {load.status === "ok" && load.papers.length === 0 && (
        <div className="card empty">No papers are published yet. Check back soon.</div>
      )}
      {load.status === "ok" && load.papers.length > 0 && (
        <div className="grid g-side">
          <div className="card">
            <table className="list">
              <thead>
                <tr>
                  <th>Paper</th>
                  <th>Section {load.papers[0].section}</th>
                  <th>Your attempts</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {load.papers.map((p) => {
                  // Attempts come newest first.
                  const mine = load.attempts.filter((a) => a.paper.id === p.id);
                  const active = mine.find((a) => a.status === "active");
                  const last = mine[0];
                  const busy = busyPaper === p.id;
                  return (
                    <tr key={p.id}>
                      <td>
                        <b>
                          {p.source} {p.year}
                        </b>
                        <br />
                        <span className="small muted">
                          Biology {p.paper_code} · {p.question_count} {p.question_count === 1 ? "question" : "questions"}
                        </span>
                      </td>
                      <td>{p.total_marks != null ? `${p.total_marks} marks` : "—"}</td>
                      <td>
                        <AttemptPill attempt={active ?? last} />
                      </td>
                      <td>
                        <div className="row" style={{ justifyContent: "flex-end" }}>
                          {active ? (
                            <>
                              <button type="button" className="btn sm" disabled={busy} onClick={() => open(p, false)}>
                                Continue
                              </button>
                              <button
                                type="button"
                                className="btn sm quiet"
                                disabled={busy}
                                onClick={() => open(p, true)}
                              >
                                Start fresh
                              </button>
                            </>
                          ) : (
                            <button type="button" className="btn sm ghost" disabled={busy} onClick={() => open(p, false)}>
                              {busy ? "Opening…" : "Start"}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="stack">
            <div className="note">
              Questions with drawings, tables or graphs are shown but not marked. Check them against the scheme
              yourself.
            </div>
            <div className="note">Your answers save as you type. You can leave a paper and continue later.</div>
          </div>
        </div>
      )}
    </>
  );
}

function AttemptPill({ attempt }: { attempt: Attempt | undefined }) {
  if (!attempt) return <span className="pill">Not started</span>;
  const p = attempt.progress;
  if (attempt.status === "active") {
    return (
      <span className="pill warn">
        In progress · {p.answered} of {p.markable} answered
      </span>
    );
  }
  if (p.marked > 0) {
    return (
      <>
        <span className="pill ok">
          {p.marks_awarded} / {p.marks_marked}
        </span>{" "}
        <span className="small muted">· {shortDate(attempt.created_at)}</span>
      </>
    );
  }
  return <span className="pill">Closed · {shortDate(attempt.created_at)}</span>;
}
