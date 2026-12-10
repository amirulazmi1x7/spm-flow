// Home · your subjects (DESIGN.md §5.6; plan: docs/plans/redesign-home.md). Where students land
// after signing in. Biology is a glass folder whose trial papers fan out on hover; Chemistry and
// Physics are greyed "coming soon" folders. The Biology folder opens the paper library
// (/student/biology); a fanned paper opens Practice (in progress) or its results (fully marked).
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { Arrow } from "../../components/Arrow";
import { SubjectFolder } from "../../components/SubjectFolder";
import type { FolderSheet } from "../../components/SubjectFolder";
import { delay, useReveal } from "../../components/motion/useReveal";

type Paper = Schemas["PaperOut"];
type Attempt = Schemas["AttemptOut"];

export const LIBRARY = "/student/biology";
const FAN_MAX = 5;

function finished(a: Attempt): boolean {
  return a.progress.markable > 0 && a.progress.marked >= a.progress.markable;
}

export default function Home() {
  const { state } = useAuth();
  const [load, setLoad] = useState<
    { status: "loading" } | { status: "error"; message: string } | { status: "ok"; papers: Paper[]; attempts: Attempt[] }
  >({ status: "loading" });
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([unwrap(api.GET("/api/papers")), unwrap(api.GET("/api/attempts"))])
      .then(([papers, attempts]) => !cancelled && setLoad({ status: "ok", papers, attempts }))
      .catch((err: unknown) => {
        if (!cancelled) {
          setLoad({ status: "error", message: err instanceof ApiError ? err.message : "Couldn't load your subjects." });
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);
  useReveal(rootRef, load.status !== "loading");

  const name = state.status === "signed-in" ? state.user.email.split("@")[0] : "";
  const papers = load.status === "ok" ? load.papers : [];
  const attempts = load.status === "ok" ? load.attempts : [];
  // Attempts come newest first, so find() gives each paper's newest active attempt.
  const activeFor = (p: Paper) => attempts.find((a) => a.status === "active" && a.paper.id === p.id);
  const inProgress = papers.filter((p) => {
    const a = activeFor(p);
    return a !== undefined && !finished(a);
  });
  const current = attempts.find((a) => a.status === "active" && !finished(a) && papers.some((p) => p.id === a.paper.id));
  const newestFirst = [...papers].sort((a, b) => b.year - a.year || b.id - a.id);

  const sheets: FolderSheet[] = newestFirst.slice(0, FAN_MAX).map((p) => {
    const a = activeFor(p);
    const kertas = p.paper_code.split("/")[1] ?? p.paper_code;
    let pen: string | undefined;
    if (a) {
      const { answered, markable, marked, marks_awarded, marks_markable } = a.progress;
      pen = marked > 0 ? `${marks_awarded}/${marks_markable}` : markable > 0 ? `${answered}/${markable}` : undefined;
    }
    return {
      key: p.id,
      // Same as the Library card: a fully marked paper opens its results, one in progress opens Practice.
      to: a ? (finished(a) ? `/student/attempts/${a.id}/results` : `/student/attempts/${a.id}`) : LIBRARY,
      label: a ? `${finished(a) ? "Review" : "Continue"} ${p.source} ${p.year}` : `${p.source} ${p.year} in the Biology papers`,
      head: `PERCUBAAN SPM ${p.year}`,
      title: ["BIOLOGI", `Kertas ${kertas}`],
      meta: p.source,
      pen,
    };
  });

  const count = `${papers.length} trial paper${papers.length === 1 ? "" : "s"}`;
  const meta = inProgress.length > 0 ? `${count} · ${inProgress.length} in progress` : count;

  return (
    <div className="home" ref={rootRef}>
      <section className="home-hero" aria-labelledby="home-title">
        <h1 id="home-title" className="home-title">
          <span className="line-mask" data-line data-onload style={delay(120)}>
            <span>Hi, {name}</span>
          </span>
        </h1>
        {/* Still the heading for the folder row (screen readers), shown as the greeting's subtitle. */}
        <h2 className="home-sub" data-reveal="" data-onload="" style={delay(180)}>
          Pick a subject to practise.
        </h2>
      </section>

      {load.status === "error" && (
        <p className="form-error" role="alert">
          {load.message}
        </p>
      )}
      <ul className="home-folders">
        <li className="home-folder" data-reveal="" data-onload="" style={delay(200)}>
          <SubjectFolder
            title="Biology"
            meta={load.status === "loading" ? "Loading…" : meta}
            to={LIBRARY}
            label={`Biology: ${meta}. Open the papers`}
            sheets={sheets}
            more={Math.max(0, papers.length - FAN_MAX)}
          />
          {current && (
            <Link className="btn pen home-continue" to={`/student/attempts/${current.id}`}>
              Continue {current.paper.source} {current.paper.year} <Arrow />
            </Link>
          )}
        </li>
        {["Chemistry", "Physics"].map((s, i) => (
          <li key={s} className="home-folder" data-reveal="" data-onload="" style={delay(270 + i * 70)}>
            <SubjectFolder title={s} meta="Coming soon" soon />
          </li>
        ))}
      </ul>
    </div>
  );
}
