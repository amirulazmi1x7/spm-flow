// Paper library: published papers (GET /api/papers) next to my attempts (GET /api/attempts).
// Layout: "Trial papers" hero, a Continue panel for my newest paper in progress, then a grid of
// paper cards. A card's pill is Continue (in progress), Review (every part marked) or Start;
// a small link under the title offers Start fresh / Try again. Attempts are only closed by
// "start fresh", which opens a new one, so a paper's state comes from its active attempt.
// Plan: docs/plans/redesign-library.md; design: DESIGN.md §4.10, §4.11, §5.1, §6.1.
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { Arrow } from "../../components/Arrow";
import { PaperCover } from "../../components/PaperCover";
import { delay, useReveal } from "../../components/motion/useReveal";
import { PenScore } from "../../components/pen/PenScore";

type Paper = Schemas["PaperOut"];
type Attempt = Schemas["AttemptOut"];
type Load =
  { status: "loading" } | { status: "error"; message: string } | { status: "ok"; papers: Paper[]; attempts: Attempt[] };

function errorMessage(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

function shortDate(iso: string): string {
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

/** Every markable part is marked: the paper is done and the card offers Review. */
function finished(a: Attempt): boolean {
  return a.progress.markable > 0 && a.progress.marked >= a.progress.markable;
}

function parts(n: number): string {
  return n === 1 ? "part" : "parts";
}

export default function Library() {
  const navigate = useNavigate();
  const [load, setLoad] = useState<Load>({ status: "loading" });
  const [busyPaper, setBusyPaper] = useState<number | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);
  const gridRef = useRef<HTMLUListElement>(null);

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

  // Cards reveal 70ms apart within a row, restarting each row (§6.1). The row length depends on
  // the window, so read the grid's column count once the cards exist.
  const ready = load.status === "ok";
  useLayoutEffect(() => {
    const grid = gridRef.current;
    if (!ready || !grid) return;
    const cols = Math.max(1, getComputedStyle(grid).gridTemplateColumns.split(" ").length);
    Array.from(grid.children).forEach((card, i) => {
      (card as HTMLElement).style.setProperty("--d", `${70 * (i % cols)}ms`);
    });
  }, [ready]);
  useReveal(rootRef, ready);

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

  // Attempts come newest first. The Continue panel shows the newest active, unfinished attempt
  // on a paper that is still published.
  const papers = load.status === "ok" ? load.papers : [];
  const attempts = load.status === "ok" ? load.attempts : [];
  const current = attempts.find(
    (a) => a.status === "active" && !finished(a) && papers.some((p) => p.id === a.paper.id),
  );
  const currentPaper = current && papers.find((p) => p.id === current.paper.id);

  return (
    <div className="library" ref={rootRef}>
      {/* With a Continue panel, the title and the panel share the first screen. */}
      <div className={current && currentPaper ? "lib-first" : undefined}>
        <section className="lib-hero" aria-labelledby="lib-title">
          <p className="results-kicker">Biology</p>
          <h1 id="lib-title" className="lib-title">
            <span className="line-mask" data-line data-onload style={delay(120)}>
              <span>Trial papers</span>
            </span>
          </h1>
        </section>
        {current && currentPaper && (
          <ContinuePanel
            attempt={current}
            paper={currentPaper}
            busy={busyPaper === currentPaper.id}
            onStartFresh={() => open(currentPaper, true)}
          />
        )}
      </div>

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
      {load.status === "ok" && load.papers.length === 0 && (
        <p className="lib-empty">No trial papers yet. Your teacher will add them here.</p>
      )}

      {load.status === "ok" && load.papers.length > 0 && (
        <section className="lib-all" aria-labelledby="lib-all-title">
          <h2 id="lib-all-title" className="lib-all-title" data-reveal>
            All papers <sup>({String(load.papers.length).padStart(2, "0")})</sup>
          </h2>
          {actionError && (
            <p className="form-error" role="alert">
              {actionError}
            </p>
          )}
          <ul className="lib-grid" ref={gridRef}>
            {load.papers.map((p) => {
              const mine = load.attempts.filter((a) => a.paper.id === p.id);
              return (
                <PaperCard
                  key={p.id}
                  paper={p}
                  active={mine.find((a) => a.status === "active")}
                  last={mine[0]}
                  busy={busyPaper === p.id}
                  onOpen={(fresh) => open(p, fresh)}
                />
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
}

function ContinuePanel({
  attempt,
  paper,
  busy,
  onStartFresh,
}: {
  attempt: Attempt;
  paper: Paper;
  busy: boolean;
  onStartFresh: () => void;
}) {
  const { answered, markable } = attempt.progress;
  const marks = paper.total_marks != null ? `${paper.total_marks} · ` : "";
  const questions = `${paper.question_count} ${paper.question_count === 1 ? "question" : "questions"}`;
  return (
    <section className="lib-continue" aria-labelledby="lib-continue-title">
      <div className="lib-continue-frame" data-reveal>
        <PaperCover paper={paper} size="lg" />
        <span className="lib-pen-note" aria-hidden="true">
          {answered}/{markable} done
        </span>
      </div>
      <div className="lib-continue-body">
        <p className="lib-continue-label" data-reveal style={delay(70)}>
          Continue ›
        </p>
        <h2 id="lib-continue-title" className="lib-continue-title">
          <span className="line-mask" data-line data-onload style={delay(210)}>
            <span>{paper.source}</span>
          </span>
          <span className="line-mask" data-line data-onload style={delay(300)}>
            <span>{paper.year}</span>
          </span>
        </h2>
        <dl className="lib-facts" data-reveal style={delay(140)}>
          <dt>Paper</dt>
          <dd>
            Biology {paper.paper_code} · Section {paper.section}
          </dd>
          <dt>Marks</dt>
          <dd>
            {marks}
            {questions}
          </dd>
          <dt>Answered</dt>
          <dd>
            {answered} of {markable} {parts(markable)}
          </dd>
          <dt>Started</dt>
          <dd>{shortDate(attempt.created_at)}</dd>
        </dl>
        {markable > 0 && (
          <div
            className="lib-progress"
            role="img"
            aria-label={`${answered} of ${markable} ${parts(markable)} answered`}
            data-reveal
            style={delay(210)}
          >
            {Array.from({ length: markable }, (_, i) => (
              <span key={i} className={i < answered ? "on" : undefined} />
            ))}
          </div>
        )}
        <div className="lib-continue-actions" data-reveal style={delay(280)}>
          <Link className="btn lg" to={`/student/attempts/${attempt.id}`}>
            Continue paper <Arrow />
          </Link>
          <button type="button" className="btn textlink" disabled={busy} onClick={onStartFresh}>
            Start fresh
          </button>
        </div>
      </div>
    </section>
  );
}

function PaperCard({
  paper,
  active,
  last,
  busy,
  onOpen,
}: {
  paper: Paper;
  active: Attempt | undefined;
  last: Attempt | undefined;
  busy: boolean;
  onOpen: (startFresh: boolean) => void;
}) {
  const name = `${paper.source} ${paper.year}`;
  // Finished active attempt, or (only if an attempt was closed some other way) the newest closed one.
  const reviewed = active ? (finished(active) ? active : undefined) : last;
  const inProgress = active && !reviewed ? active : undefined;

  // Pen on the cover: parts answered until something is marked, then the marks so far
  // (circled once every part is marked).
  const shown = inProgress ?? reviewed;
  let pen = null;
  if (inProgress && inProgress.progress.marked === 0) {
    const { answered, markable } = inProgress.progress;
    pen = (
      <span className="paper-card-pen">
        <span aria-hidden="true">
          {answered}/{markable}
        </span>
        <span className="visually-hidden">
          {answered} of {markable} {parts(markable)} answered
        </span>
      </span>
    );
  } else if (shown && shown.progress.marked > 0) {
    const { marks_awarded, marks_marked } = shown.progress;
    pen = (
      <span className="paper-card-pen">
        <PenScore got={marks_awarded} of={marks_marked} size="sm" circled={!inProgress} />
      </span>
    );
  }

  let main;
  let extra = null;
  if (inProgress) {
    main = (
      <Link
        className="btn pen paper-card-main"
        to={`/student/attempts/${inProgress.id}`}
        aria-label={`Continue ${name}`}
      >
        Continue <Arrow />
      </Link>
    );
    extra = (
      <button type="button" className="btn textlink sm paper-card-extra" disabled={busy} onClick={() => onOpen(true)}>
        Start fresh
      </button>
    );
  } else if (reviewed) {
    main = (
      <Link
        className="btn ghost paper-card-main"
        to={`/student/attempts/${reviewed.id}/results`}
        aria-label={`Review ${name}`}
      >
        Review <Arrow />
      </Link>
    );
    extra = (
      <button
        type="button"
        className="btn textlink sm paper-card-extra"
        disabled={busy}
        onClick={() => onOpen(active !== undefined)}
      >
        {busy ? "Opening…" : "Try again"}
      </button>
    );
  } else {
    main = (
      <button
        type="button"
        className="btn paper-card-main"
        disabled={busy}
        onClick={() => onOpen(false)}
        aria-label={`Start ${name}`}
      >
        {busy ? "Opening…" : "Start"} <Arrow />
      </button>
    );
  }

  return (
    // The li carries the scroll reveal; the inner div carries the hover motion, so the reveal's
    // per-card delay never slows the hover down.
    <li className="paper-card" data-reveal>
      <div className="paper-card-inner">
        <div className="paper-card-frame">
          <PaperCover paper={paper} size="sm" />
          {pen}
        </div>
        <div className="paper-card-row">
          <div className="paper-card-name">
            <h3>
              {paper.source} <span>{paper.year}</span>
            </h3>
            {extra}
          </div>
          {main}
        </div>
      </div>
    </li>
  );
}
