// Paper library (first version): lists the published papers from
// GET /api/papers, with loading, error and empty states. "Continue …",
// "Start fresh" and filters come next (schedule, Dec 2).
import { useEffect, useState } from "react";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";

type Paper = Schemas["PaperOut"];
type Load = { status: "loading" } | { status: "error"; message: string } | { status: "ok"; papers: Paper[] };

export default function Library() {
  const [load, setLoad] = useState<Load>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    unwrap(api.GET("/api/papers"))
      .then((papers) => !cancelled && setLoad({ status: "ok", papers }))
      .catch((err: unknown) => {
        if (cancelled) return;
        setLoad({ status: "error", message: err instanceof ApiError ? err.message : "Couldn't load the papers." });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <>
      <h1>Trial papers</h1>
      <p className="sub">
        Paper 2, Section A. Answer in English. Your answers are marked point by point against each paper's answer
        scheme.
      </p>

      {load.status === "loading" && <p className="sub" role="status">Loading papers…</p>}
      {load.status === "error" && (
        <p className="form-error" role="alert">
          {load.message}
        </p>
      )}
      {load.status === "ok" && load.papers.length === 0 && (
        <div className="card empty">No papers are published yet. Check back soon.</div>
      )}
      {load.status === "ok" && load.papers.length > 0 && (
        <ul className="paper-list">
          {load.papers.map((p) => (
            <li key={p.id} className="card paper">
              <div>
                <h3>
                  {p.source} {p.year}
                </h3>
                <div className="meta">
                  {p.paper_code} · Section {p.section} · {p.question_count} questions
                  {p.total_marks != null && <> · {p.total_marks} marks</>}
                </div>
              </div>
              <button type="button" className="btn" disabled title="Practice screen coming next">
                Start
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
