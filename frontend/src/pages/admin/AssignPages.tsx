// Assign pages (spec: docs/plans/admin-assign-pages.md, screen 17): for Section A questions 1–8,
// choose the question-PDF pages and scheme-PDF pages, then start the extraction.
// Route: /admin/papers/:paperId/pages
//
// - Autosave: each change is saved 0.6 s after the last click. One save chain runs at a time
//   and keeps sending the newest map until the server holds what's on screen; then the review
//   is re-fetched (tagged, so an older response never replaces a newer one) for the estimate.
// - The tab always shows the PDF of the cell being assigned (the "target").
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { ConfirmButton } from "./ConfirmButton";

type Review = Schemas["ExtractionReview"];
type Row = Schemas["PageMapRow"];
type PageMap = Record<string, Row>;
type Kind = "question" | "scheme";
type Target = { question: number; kind: Kind };

const NUMBERS = [1, 2, 3, 4, 5, 6, 7, 8];
const SAVE_DELAY_MS = 600;
const PDF_NAME: Record<Kind, string> = { question: "Question PDF", scheme: "Scheme PDF" };

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

/** 409s that mean the paper's status changed under us: reload into the right state. */
function statusChanged(err: unknown): boolean {
  return err instanceof ApiError && err.status === 409 && (err.code === "extraction_running" || err.code === "paper_frozen");
}

/** "1 page" / "4 pages" / "no pages" */
function count(n: number): string {
  return n === 0 ? "no pages" : n === 1 ? "1 page" : `${n} pages`;
}

/** [2,3,4,6] → "2–4, 6"; [] → "—" */
function ranges(pages: number[]): string {
  if (pages.length === 0) return "—";
  const parts: string[] = [];
  let start = pages[0];
  let prev = pages[0];
  for (const p of [...pages.slice(1), Infinity]) {
    if (p === prev + 1) {
      prev = p;
      continue;
    }
    parts.push(start === prev ? `${start}` : `${start}–${prev}`);
    start = prev = p;
  }
  return parts.join(", ");
}

/** "1 request" / "16 requests" */
function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** "Q1", "Q1 and Q2", "Q1, Q2 and Q3" */
function listQuestions(ns: number[]): string {
  const qs = ns.map((n) => `Q${n}`);
  return qs.length <= 1 ? qs.join("") : `${qs.slice(0, -1).join(", ")} and ${qs[qs.length - 1]}`;
}

function rowOf(m: PageMap, n: number): Row {
  return m[String(n)] ?? { question_pages: [], scheme_pages: [] };
}

function copyMap(m: PageMap): PageMap {
  return Object.fromEntries(
    NUMBERS.map((n) => {
      const r = rowOf(m, n);
      return [String(n), { question_pages: [...r.question_pages].sort((a, b) => a - b), scheme_pages: [...r.scheme_pages].sort((a, b) => a - b) }];
    }),
  );
}

/** Canonical JSON: rows 1–8 in order, sorted pages, so equal maps compare equal. */
function mapJson(m: PageMap): string {
  return JSON.stringify(copyMap(m));
}

function pagesOf(r: Row, kind: Kind): number[] {
  return kind === "question" ? r.question_pages : r.scheme_pages;
}

export default function AssignPages() {
  const params = useParams();
  const paperId = /^\d+$/.test(params.paperId ?? "") ? Number(params.paperId) : 0;
  const [load, setLoad] = useState<{ status: "loading" } | { status: "missing" } | { status: "error"; message: string } | { status: "ok" }>({
    status: "loading",
  });
  const [review, setReview] = useState<Review | null>(null);
  const [map, setMap] = useState<PageMap>({});
  const [target, setTarget] = useState<Target>({ question: 1, kind: "question" });
  const [alert, setAlert] = useState("");
  const [announce, setAnnounce] = useState("");
  const [saveLine, setSaveLine] = useState("");
  const [confirm, setConfirm] = useState("");
  const [starting, setStarting] = useState(false);
  const [preview, setPreview] = useState<{ kind: Kind; page: number; attempt: number } | null>(null);
  const navigate = useNavigate();

  const mounted = useRef(true);
  const mapRef = useRef<PageMap>({});
  const saved = useRef("");
  const timer = useRef<number | null>(null);
  const chain = useRef<Promise<boolean> | null>(null);
  const fetchSeq = useRef(0);
  mapRef.current = map;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const clearTimer = () => {
    if (timer.current !== null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
  };

  const init = useCallback((r: Review) => {
    clearTimer();
    const m = copyMap(r.page_map);
    saved.current = mapJson(m);
    mapRef.current = m;
    setReview(r);
    setMap(m);
    setConfirm("");
    setPreview(null);
    setAlert("");
    setAnnounce("");
    setSaveLine("");
  }, []);

  const loadReview = useCallback(async () => {
    if (paperId <= 0) {
      setLoad({ status: "missing" });
      return;
    }
    fetchSeq.current++; // any quiet re-fetch still in flight is now outdated
    try {
      const r = await unwrap(api.GET("/api/admin/papers/{paper_id}/extraction", { params: { path: { paper_id: paperId } } }));
      if (!mounted.current) return;
      init(r);
      setLoad({ status: "ok" });
    } catch (err) {
      if (!mounted.current) return;
      if (err instanceof ApiError && err.status === 404) setLoad({ status: "missing" });
      else setLoad((l) => (l.status === "ok" ? l : { status: "error", message: errorText(err, "Couldn't load this paper.") }));
    }
  }, [paperId, init]);

  useEffect(() => {
    void loadReview();
  }, [loadReview]);

  const refetch = useCallback(async () => {
    const seq = ++fetchSeq.current;
    try {
      const r = await unwrap(api.GET("/api/admin/papers/{paper_id}/extraction", { params: { path: { paper_id: paperId } } }));
      if (mounted.current && seq === fetchSeq.current) setReview(r);
    } catch {
      // The estimate stays "Working out…" until the next save.
    }
  }, [paperId]);

  const run = useCallback(async (): Promise<boolean> => {
    let sent = false;
    while (mapJson(mapRef.current) !== saved.current) {
      const body = copyMap(mapRef.current);
      if (mounted.current) setSaveLine("Saving…");
      try {
        const out = await unwrap(api.PUT("/api/admin/papers/{paper_id}/page-map", { params: { path: { paper_id: paperId } }, body }));
        saved.current = mapJson(out.page_map);
        sent = true;
      } catch (err) {
        if (mounted.current) {
          setSaveLine("");
          setAlert(`Couldn't save: ${errorText(err, "please try again.")}`);
          if (statusChanged(err)) void loadReview();
        }
        return false;
      }
    }
    if (sent && mounted.current) {
      setSaveLine("Saved.");
      void refetch();
    }
    return true;
  }, [paperId, refetch, loadReview]);

  const flush = useCallback((): Promise<boolean> => {
    clearTimer();
    if (chain.current) return chain.current;
    const c = run().finally(() => {
      chain.current = null;
    });
    chain.current = c;
    return c;
  }, [run]);

  const schedule = useCallback(() => {
    clearTimer();
    timer.current = window.setTimeout(() => void flush(), SAVE_DELAY_MS);
  }, [flush]);

  // Leaving with unsaved changes: warn on reload/close, and save on the way out of the screen.
  useEffect(() => {
    const unsaved = () => mapJson(mapRef.current) !== saved.current;
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (unsaved()) e.preventDefault();
    };
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => {
      window.removeEventListener("beforeunload", onBeforeUnload);
      if (unsaved()) void flush();
    };
  }, [flush]);

  function choose(t: Target) {
    setTarget(t);
    setPreview((p) => (p && p.kind !== t.kind ? null : p));
    setAnnounce(`Assigning: Q${t.question} · ${PDF_NAME[t.kind]}.`);
  }

  function toggle(page: number) {
    const key = target.kind === "question" ? "question_pages" : "scheme_pages";
    const row = rowOf(mapRef.current, target.question);
    const has = row[key].includes(page);
    const next = has ? row[key].filter((p) => p !== page) : [...row[key], page].sort((a, b) => a - b);
    const m = { ...mapRef.current, [String(target.question)]: { ...row, [key]: next } };
    mapRef.current = m;
    setMap(m);
    setConfirm("");
    setAnnounce(
      has
        ? `Removed page ${page} from Q${target.question} · ${PDF_NAME[target.kind]}.`
        : `Added page ${page} to Q${target.question} · ${PDF_NAME[target.kind]}.`,
    );
    schedule();
  }

  async function start(confirmReplace: boolean): Promise<boolean> {
    setAlert("");
    setStarting(true);
    try {
      if (!(await flush())) return false;
      await unwrap(
        api.POST("/api/admin/papers/{paper_id}/extract", {
          params: { path: { paper_id: paperId } },
          body: { confirm_replace: confirmReplace },
        }),
      );
      if (mounted.current) navigate("/admin");
      return true;
    } catch (err) {
      if (!mounted.current) return false;
      if (err instanceof ApiError && err.code === "confirmation_required") {
        setConfirm(err.message);
      } else {
        setAlert(errorText(err, "Couldn't start the extraction."));
        if (statusChanged(err)) void loadReview();
      }
      return false;
    } finally {
      if (mounted.current) setStarting(false);
    }
  }

  if (load.status === "loading") return <FullPageMessage>Loading the paper…</FullPageMessage>;
  if (load.status === "missing" || load.status === "error" || !review) {
    return (
      <div className="admin-page staff-page">
        <div className="card empty">
          <p role="alert">{load.status === "error" ? load.message : "This paper doesn't exist."}</p>
          <p>
            <Link to="/admin">Back to Papers</Link>
          </p>
        </div>
      </div>
    );
  }

  const paper = review.paper;
  const label = `${paper.source} ${paper.year} · ${paper.paper_code}`;
  const pageCount: Record<Kind, number> = { question: paper.question_page_count, scheme: paper.scheme_page_count };
  const frozen = paper.status === "published" || paper.status === "unpublished";

  let body: JSX.Element;
  if (paper.status === "extracting") {
    body = (
      <div className="card empty">
        <p>Extraction is running for this paper. Pages can't change until it finishes.</p>
        <p>
          <Link to="/admin">Back to Papers</Link>
        </p>
      </div>
    );
  } else if (frozen) {
    body = (
      <>
        <p className="small">This paper is {paper.status}, so its pages can't change.</p>
        <PageTable map={map} review={review} />
      </>
    );
  } else if (pageCount.question === 0 && pageCount.scheme === 0) {
    body = (
      <div className="card empty">
        <p>This paper has no pages to assign.</p>
      </div>
    );
  } else {
    const missing = NUMBERS.filter((n) => rowOf(map, n).question_pages.length === 0 || rowOf(map, n).scheme_pages.length === 0);
    const est = review.estimate;
    const fresh = est !== null && mapJson(review.page_map) === mapJson(map);
    const nothingNew = est !== null && fresh && est.requests_to_make === 0;
    const kind = target.kind;
    const usedBy = (page: number) => NUMBERS.filter((n) => pagesOf(rowOf(map, n), kind).includes(page));
    const inTarget = (page: number) => pagesOf(rowOf(map, target.question), kind).includes(page);

    body = (
      <div className="assign-grid">
        <section className="assign-table" aria-label="Pages for each question">
          <PageTable map={map} review={review} target={target} onChoose={choose} />

          <div className="card start-box">
            {missing.length > 0 ? (
              <p className="small">Every question needs pages from both PDFs first. Missing: {listQuestions(missing)}.</p>
            ) : !fresh || est === null ? (
              <p className="small muted">Working out the estimate…</p>
            ) : (
              <>
                <p className="small">
                  Estimate: {plural(est.requests_to_make, "request")} · {plural(est.pages_to_send, "page")} · about ${est.estimated_usd}{" "}
                  (worst case ${est.worst_case_usd}).
                </p>
                {est.requests_reused > 0 && <p className="small muted">{plural(est.requests_reused, "saved result")} will be reused at no cost.</p>}
                <p className="small muted">
                  Spent on the site in the last 24 hours: ${est.spend_last_24h_usd} of ${est.ceiling_usd}.
                </p>
                {est.would_replace.length > 0 && (
                  <p className="small flag">
                    This will rebuild {listQuestions(est.would_replace)}. Corrections you made to {est.would_replace.length === 1 ? "it" : "them"} on
                    the Extraction check will be lost.
                  </p>
                )}
                {nothingNew && (
                  <p className="small">
                    Nothing new to extract: every result for these pages is already saved.
                    {NUMBERS.some((n) => runNote(review, n).startsWith("Not found")) && " Change the pages of the questions marked \"not found\" first."}
                  </p>
                )}
              </>
            )}
            <button type="button" className="btn" disabled={missing.length > 0 || nothingNew || starting} onClick={() => void start(false)}>
              {starting ? "Starting…" : "Start extraction"}
            </button>
            {confirm && (
              <div className="confirm-start">
                <p className="small flag">{confirm}</p>
                <ConfirmButton
                  label="Confirm and start"
                  tone="primary"
                  question="Start the extraction and rebuild these questions?"
                  confirmLabel="Start"
                  onConfirm={() => start(true)}
                />
              </div>
            )}
          </div>
        </section>

        <section className="assign-picker" aria-label="PDF pages">
          <div className="subtabs" role="group" aria-label="Which PDF">
            {(["question", "scheme"] as Kind[]).map((k) => (
              <button
                key={k}
                type="button"
                className={k === kind ? "on" : undefined}
                aria-pressed={k === kind}
                onClick={() => k !== kind && choose({ question: target.question, kind: k })}
              >
                {PDF_NAME[k]} ({pageCount[k]})
              </button>
            ))}
          </div>
          <p className="assigning">
            Assigning: Q{target.question} · {PDF_NAME[kind]}
          </p>
          {pageCount[kind] === 0 ? (
            <p className="small muted">This PDF has no pages.</p>
          ) : (
            <ul className="thumbs">
              {Array.from({ length: pageCount[kind] }, (_, i) => i + 1).map((page) => {
                const users = usedBy(page);
                const on = inTarget(page);
                return (
                  <li key={`${kind}-${page}`}>
                    <button
                      type="button"
                      className="thumb"
                      aria-pressed={on}
                      aria-label={`Page ${page}, ${users.length ? `used by ${listQuestions(users)}` : "not used"}`}
                      onClick={() => toggle(page)}
                    >
                      <img
                        src={`/api/admin/papers/${paperId}/pages/${kind}/${page}`}
                        loading="lazy"
                        alt=""
                        onError={(e) => {
                          e.currentTarget.style.display = "none";
                        }}
                      />
                      <span className="thumb-label">
                        p. {page}
                        {on && " ✓"}
                      </span>
                      <span className="thumb-tags">{users.map((n) => `Q${n}`).join(" ")}</span>
                    </button>
                    <button
                      type="button"
                      className="btn quiet sm larger"
                      id={`larger-${kind}-${page}`}
                      aria-label={`View page ${page} larger`}
                      onClick={() => setPreview({ kind, page, attempt: 0 })}
                    >
                      Larger
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {preview && preview.kind === kind && (
            <LargePage
              paperId={paperId}
              preview={preview}
              onRetry={() => setPreview({ ...preview, attempt: preview.attempt + 1 })}
              onClose={() => {
                const back = `larger-${preview.kind}-${preview.page}`;
                setPreview(null);
                setTimeout(() => document.getElementById(back)?.focus(), 0);
              }}
            />
          )}
        </section>
      </div>
    );
  }

  return (
    <div className="admin-page staff-page assign-pages">
      <p className="small">
        <Link to="/admin">← Papers</Link>
      </p>
      <h1>Assign pages</h1>
      <p className="sub">
        {label} · Question PDF: {count(pageCount.question)} · Scheme PDF: {count(pageCount.scheme)}
      </p>
      {!frozen && paper.status !== "extracting" && (
        <p className="small muted">
          For each of questions 1–8, choose the pages that hold the question and the pages that hold its answer scheme. A page can belong to
          more than one question. Changes save automatically.
        </p>
      )}

      <p className="flag" role="alert">
        {alert}
      </p>
      <p className="small" role="status">
        {announce}
      </p>
      <p className="small muted">{saveLine}</p>

      {body}
    </div>
  );
}

function runNote(review: Review, n: number): string {
  const q = review.questions[n - 1];
  if (!q) return "";
  const states = [q.question_run.state, q.scheme_run.state];
  if (states.includes("not_found")) return "Not found on these pages last run. Check the pages.";
  if (states.includes("failed")) return "Extraction failed for this question last run. Starting again retries it.";
  return "";
}

function PageTable({
  map,
  review,
  target,
  onChoose,
}: {
  map: PageMap;
  review: Review;
  target?: Target;
  onChoose?: (t: Target) => void;
}) {
  return (
    <div className="card table-scroll">
      <table className="list">
        <caption className="visually-hidden">Pages for each question</caption>
        <thead>
          <tr>
            <th scope="col">Question</th>
            <th scope="col">Question pages</th>
            <th scope="col">Scheme pages</th>
          </tr>
        </thead>
        <tbody>
          {NUMBERS.flatMap((n) => {
            const row = rowOf(map, n);
            const note = onChoose ? runNote(review, n) : "";
            const cell = (kind: Kind) => {
              const pages = pagesOf(row, kind);
              if (!onChoose || !target) return <td key={kind}>{ranges(pages)}</td>;
              const on = target.question === n && target.kind === kind;
              return (
                <td key={kind}>
                  <button
                    type="button"
                    className={on ? "cell on" : "cell"}
                    aria-pressed={on}
                    aria-label={`Q${n} ${kind} pages: ${pages.length ? ranges(pages) : "none"}`}
                    onClick={() => onChoose({ question: n, kind })}
                  >
                    {ranges(pages)}
                  </button>
                </td>
              );
            };
            const rows = [
              <tr key={n} className={note ? "warn" : undefined}>
                <th scope="row">Q{n}</th>
                {cell("question")}
                {cell("scheme")}
              </tr>,
            ];
            if (note) {
              rows.push(
                <tr key={`${n}-note`} className="warn-note">
                  <td colSpan={3} className="small flag">
                    {note}
                  </td>
                </tr>,
              );
            }
            return rows;
          })}
        </tbody>
      </table>
    </div>
  );
}

function LargePage({
  paperId,
  preview,
  onRetry,
  onClose,
}: {
  paperId: number;
  preview: { kind: Kind; page: number; attempt: number };
  onRetry: () => void;
  onClose: () => void;
}) {
  const [state, setState] = useState<"loading" | "ok" | "error">("loading");
  const close = useRef<HTMLButtonElement>(null);
  const name = `${PDF_NAME[preview.kind]}, page ${preview.page}`;

  useEffect(() => {
    setState("loading");
  }, [preview.kind, preview.page, preview.attempt]);

  useEffect(() => {
    close.current?.focus();
  }, [preview.kind, preview.page]);

  return (
    <figure className="card large-page">
      <div className="row">
        <figcaption className="small">{name}</figcaption>
        <button ref={close} type="button" className="btn quiet sm" onClick={onClose}>
          Close
        </button>
      </div>
      {state === "loading" && <p className="small muted">Loading page {preview.page}…</p>}
      {state === "error" ? (
        <p className="small">
          Couldn't load the large page.{" "}
          <button type="button" className="btn quiet sm" onClick={onRetry}>
            Try again
          </button>
        </p>
      ) : (
        <img
          key={`${preview.kind}-${preview.page}-${preview.attempt}`}
          src={`/api/admin/papers/${paperId}/pages/${preview.kind}/${preview.page}?size=full`}
          alt={name}
          onLoad={() => setState("ok")}
          onError={() => setState("error")}
        />
      )}
    </figure>
  );
}
