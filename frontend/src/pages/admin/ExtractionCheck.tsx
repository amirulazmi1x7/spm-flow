// Extraction check (spec: docs/plans/admin-extraction-check.md, screen 13): read what the AI
// extracted for questions 1–8 beside the scans, correct it, re-extract a question, publish.
// Route: /admin/papers/:paperId (?q=1…8 picks the question)
//
// - One question at a time; the scans of that question on the left, its draft on the right.
// - Edit / Save / Cancel per block (question text, one part's settings, one point). Each block
//   maps to one endpoint and sends only the fields that changed. After a save the review is
//   re-fetched (problems change), then the block closes. Open blocks live in page-level maps so
//   they survive switching questions and re-fetches; drafts whose block is gone are dropped.
import { useCallback, useEffect, useRef, useState } from "react";
import type { Dispatch, FormEvent, SetStateAction } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { ConfirmButton } from "./ConfirmButton";

type Review = Schemas["ExtractionReview"];
type Paper = Schemas["AdminPaper"];
type Question = Schemas["DraftQuestion"];
type Sub = Schemas["DraftSubQuestion"];
type Point = Schemas["DraftPoint"];
type Run = Schemas["ExtractionRunState"];
type Kind = "question" | "scheme";
type AnswerType = Sub["answer_type"];
type SchemeKind = Sub["scheme_kind"];

type QForm = { stem: string; diagram: string };
type NoteRow = { kind: "accept" | "reject"; point: string; text: string };
type SForm = {
  prompt: string;
  marks: string;
  task: string;
  answerType: AnswerType;
  schemeKind: SchemeKind;
  ruleType: "all" | "any_n";
  ruleN: string;
  notes: NoteRow[];
};
type PForm = { code: string; text: string; alternatives: string; terms: string; pair: string };
type Draft<F> = { form: F; base: F; saving: boolean; error: string };
type Drafts<F> = Record<string, Draft<F>>;

const PDF_NAME: Record<Kind, string> = { question: "Question paper", scheme: "Answer scheme" };
const STATUS: Record<Paper["status"], { label: string; tone: string }> = {
  needs_pages: { label: "Needs pages", tone: "pill info" },
  extracting: { label: "Extracting…", tone: "pill info" },
  needs_check: { label: "Needs check", tone: "pill warn" },
  failed: { label: "Extraction stopped", tone: "pill bad" },
  published: { label: "Published", tone: "pill ok" },
  unpublished: { label: "Unpublished", tone: "pill" },
};
const ANSWER_TYPES: Record<AnswerType, string> = {
  text: "Text",
  drawing: "Drawing",
  table: "Table",
  graph: "Graph",
  calculation: "Calculation",
};
const SCHEME_KINDS: Record<SchemeKind, string> = {
  exact: "Exact answer",
  sample: "Sample answer (equivalent wording accepted)",
  any_relevant: "Any relevant answer",
  f_plus_p: "Fact + matching explanation (F + P)",
};
const CODE_PATTERN = "[A-Z]{1,2}[0-9]{1,2}";

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

/** Answers that mean the paper's status changed under us (or it's gone): reload into the right state. */
function statusChanged(err: unknown): boolean {
  if (!(err instanceof ApiError)) return false;
  if (err.status === 404) return true;
  return err.status === 409 && ["not_editable", "paper_frozen", "extraction_running", "not_ready"].includes(err.code);
}

/** "Kelantan 2026 · 4551/2" */
function paperLabel(p: Paper): string {
  return `${p.source} ${p.year} · ${p.paper_code}`;
}

/** [2,3,4,6] → "2–4, 6" */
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

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** Part heading: ("2", "a") → "2(a)", ("2", "a(i)") → "2(a)(i)". */
function partName(number: number, label: string): string {
  return `${number}(${label.slice(0, 1)})${label.slice(1)}`;
}

/** Which question a problem string is about: "question 3 scheme: …", "2a(i): marks: …"; else null. */
function problemQuestion(s: string): number | null {
  const m = /^question (\d)\b/.exec(s) ?? /^(\d)[a-z]/.exec(s);
  return m ? Number(m[1]) : null;
}

function runWord(run: Run): string {
  switch (run.state) {
    case "done":
      return "done";
    case "not_found":
      return "not found on these pages";
    case "failed":
      return run.error ? `failed (${run.error})` : "failed";
    case "stale":
      return "pages changed since";
    default:
      return "not extracted yet";
  }
}

function lines(s: string): string[] {
  return s
    .split("\n")
    .map((x) => x.trim())
    .filter((x) => x !== "");
}

function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

// --- forms from server values, and request bodies from changed fields ---------------------------

function qForm(q: Question): QForm {
  return { stem: q.stem ?? "", diagram: q.diagram_description ?? "" };
}

function sForm(s: Sub): SForm {
  return {
    prompt: s.prompt,
    marks: s.marks === null ? "" : String(s.marks),
    task: s.task,
    answerType: s.answer_type,
    schemeKind: s.scheme_kind,
    ruleType: s.rule.type,
    ruleN: s.rule.n === null ? "" : String(s.rule.n),
    notes: s.notes.map((n) => ({ kind: n.kind, point: n.point_id ?? "", text: n.text })),
  };
}

function pForm(p: Point): PForm {
  return { code: p.code, text: p.text, alternatives: p.alternatives.join("\n"), terms: p.mandatory_terms.join("\n"), pair: p.pair ?? "" };
}

function questionBody(base: QForm, f: QForm): Schemas["QuestionPatch"] {
  const body: Schemas["QuestionPatch"] = {};
  if (f.stem.trim() !== base.stem.trim()) body.stem = f.stem.trim();
  if (f.diagram.trim() !== base.diagram.trim()) body.diagram_description = f.diagram.trim() === "" ? null : f.diagram.trim();
  return body;
}

function ruleOf(f: SForm): { type: "all" | "any_n"; n: number | null } {
  return f.ruleType === "all" ? { type: "all", n: null } : { type: "any_n", n: f.ruleN.trim() === "" ? null : Number(f.ruleN) };
}

function notesOf(f: SForm): Schemas["DraftNote"][] {
  return f.notes.filter((n) => n.text.trim() !== "").map((n) => ({ kind: n.kind, text: n.text.trim(), point_id: n.point || null }));
}

function subBody(base: SForm, f: SForm): Schemas["SubQuestionPatch"] {
  const body: Schemas["SubQuestionPatch"] = {};
  if (f.prompt.trim() !== base.prompt.trim()) body.prompt = f.prompt.trim();
  // An empty Marks is never sent: the server refuses null, and Publish lists the missing mark.
  if (f.marks.trim() !== "" && Number(f.marks) !== (base.marks.trim() === "" ? null : Number(base.marks))) body.marks = Number(f.marks);
  if (f.task.trim() !== base.task.trim()) body.task = f.task.trim();
  if (f.answerType !== base.answerType) body.answer_type = f.answerType;
  if (f.schemeKind !== base.schemeKind) body.scheme_kind = f.schemeKind;
  const rule = ruleOf(f);
  if (!same(rule, ruleOf(base))) body.rule = rule.type === "all" ? { type: "all" } : { type: "any_n", n: rule.n };
  if (!same(notesOf(f), notesOf(base))) body.notes = notesOf(f);
  return body;
}

function pointBody(base: PForm, f: PForm): Schemas["SchemePointPatch"] {
  const body: Schemas["SchemePointPatch"] = {};
  if (f.code.trim() !== base.code.trim()) body.code = f.code.trim();
  if (f.text.trim() !== base.text.trim()) body.text = f.text.trim();
  if (!same(lines(f.alternatives), lines(base.alternatives))) body.alternatives = lines(f.alternatives);
  if (!same(lines(f.terms), lines(base.terms))) body.mandatory_terms = lines(f.terms);
  if (f.pair !== base.pair) body.pair = f.pair || null;
  return body;
}

function newPointBody(f: PForm): Schemas["NewSchemePoint"] {
  return { code: f.code.trim(), text: f.text.trim(), alternatives: lines(f.alternatives), mandatory_terms: lines(f.terms), pair: f.pair || null };
}

function nextCode(points: Point[]): string {
  const codes = new Set(points.map((p) => p.code));
  let n = 1;
  while (codes.has(`P${n}`)) n++;
  return `P${n}`;
}

function isEditable(status: Paper["status"]): boolean {
  return status === "needs_check" || status === "failed";
}

/** Draft keys whose block still exists in this review. */
function liveKeys(r: Review): Set<string> {
  const keys = new Set<string>();
  for (const q of r.questions) {
    if (q.id !== null) keys.add(`q:${q.id}`);
    for (const s of q.sub_questions) {
      keys.add(`s:${s.id}`);
      keys.add(`new:${s.id}`);
      for (const p of s.points) keys.add(`p:${p.id}`);
    }
  }
  return keys;
}

function prune<F>(d: Drafts<F>, live: Set<string>, editable: boolean): Drafts<F> {
  const kept = Object.fromEntries(Object.entries(d).filter(([k]) => editable && live.has(k)));
  return Object.keys(kept).length === Object.keys(d).length ? d : kept;
}

function dirty<F>(d: Draft<F> | undefined): boolean {
  return d !== undefined && !same(d.form, d.base);
}

function focusSoon(id: string) {
  setTimeout(() => document.getElementById(id)?.focus(), 0);
}

// Keyed by paper id: a different paper starts from a clean state (no drafts, scans or alerts
// from the previous one).
export default function ExtractionCheckRoute() {
  const { paperId } = useParams();
  return <ExtractionCheck key={paperId} />;
}

function ExtractionCheck() {
  const params = useParams();
  const paperId = /^\d+$/.test(params.paperId ?? "") && Number(params.paperId) > 0 ? Number(params.paperId) : 0;
  const [searchParams, setSearchParams] = useSearchParams();
  const rawQ = searchParams.get("q");
  const q = rawQ !== null && /^[1-8]$/.test(rawQ) ? Number(rawQ) : 1;
  const navigate = useNavigate();

  const [load, setLoad] = useState<{ status: "loading" } | { status: "missing" } | { status: "error"; message: string } | { status: "ok" }>({
    status: "loading",
  });
  const [review, setReview] = useState<Review | null>(null);
  const [alert, setAlert] = useState("");
  const [announce, setAnnounce] = useState("");
  const [confirm, setConfirm] = useState("");
  const [starting, setStarting] = useState(false);
  const [qd, setQd] = useState<Drafts<QForm>>({});
  const [sd, setSd] = useState<Drafts<SForm>>({});
  const [pd, setPd] = useState<Drafts<PForm>>({});
  const [blockErrors, setBlockErrors] = useState<Record<string, string>>({});
  const [scan, setScan] = useState<{ kind: Kind; index: number; attempt: number; failed: boolean }>({
    kind: "question",
    index: 0,
    attempt: 0,
    failed: false,
  });

  const mounted = useRef(true);
  const fetchSeq = useRef(0);
  // Blocks with a save in flight. A ref, not state: a double click arrives before React re-renders
  // with `saving`, and must not send the request twice.
  const inFlight = useRef(new Set<string>());

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  // A bad ?q= is replaced by the default, without a history entry.
  useEffect(() => {
    if (rawQ !== null && !/^[1-8]$/.test(rawQ)) setSearchParams({}, { replace: true });
  }, [rawQ, setSearchParams]);

  // A new question starts its scans at page 1 of the question paper.
  useEffect(() => {
    setScan({ kind: "question", index: 0, attempt: 0, failed: false });
  }, [q]);

  const apply = useCallback((r: Review) => {
    const live = liveKeys(r);
    const editable = isEditable(r.paper.status);
    setReview(r);
    setQd((d) => prune(d, live, editable));
    setSd((d) => prune(d, live, editable));
    setPd((d) => prune(d, live, editable));
  }, []);

  const loadReview = useCallback(async () => {
    if (paperId <= 0) {
      setLoad({ status: "missing" });
      return;
    }
    const seq = ++fetchSeq.current;
    try {
      const r = await unwrap(api.GET("/api/admin/papers/{paper_id}/extraction", { params: { path: { paper_id: paperId } } }));
      if (!mounted.current || seq !== fetchSeq.current) return;
      apply(r);
      setLoad({ status: "ok" });
    } catch (err) {
      if (!mounted.current || seq !== fetchSeq.current) return;
      if (err instanceof ApiError && err.status === 404) setLoad({ status: "missing" });
      else if (load.status === "ok") setAlert(`Couldn't refresh the check: ${errorText(err, "please reload the page.")}`);
      else setLoad({ status: "error", message: errorText(err, "Couldn't load this paper.") });
    }
    // `load` is read only to choose where an error shows; re-creating on its change is harmless.
  }, [paperId, apply, load.status]);

  useEffect(() => {
    void loadReview();
    // Load once per paper; later loads are explicit (after saves and actions).
  }, [paperId]);

  // Closing or reloading the tab with an unsaved block warns (in-app links don't: no data router).
  const anyDirty = [qd, sd, pd].some((m) => Object.values(m).some((d) => dirty(d as Draft<unknown>)));
  useEffect(() => {
    if (!anyDirty) return;
    const onBeforeUnload = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", onBeforeUnload);
    return () => window.removeEventListener("beforeunload", onBeforeUnload);
  }, [anyDirty]);

  // --- blocks -------------------------------------------------------------------------------

  function open<F>(set: Dispatch<SetStateAction<Drafts<F>>>, key: string, form: F, firstField: string) {
    set((d) => ({ ...d, [key]: { form, base: form, saving: false, error: "" } }));
    setBlockErrors((e) => ({ ...e, [key]: "" }));
    focusSoon(firstField);
  }

  function change<F>(set: Dispatch<SetStateAction<Drafts<F>>>, key: string, patch: Partial<F>) {
    set((d) => (d[key] ? { ...d, [key]: { ...d[key], form: { ...d[key].form, ...patch } } } : d));
  }

  function close<F>(set: Dispatch<SetStateAction<Drafts<F>>>, key: string, focusId: string) {
    set((d) => {
      const next = { ...d };
      delete next[key];
      return next;
    });
    focusSoon(focusId);
  }

  async function save<F>(set: Dispatch<SetStateAction<Drafts<F>>>, key: string, request: () => Promise<unknown>, done: string, focusId: string) {
    if (inFlight.current.has(key)) return;
    inFlight.current.add(key);
    set((d) => (d[key] ? { ...d, [key]: { ...d[key], saving: true, error: "" } } : d));
    try {
      try {
        await request();
      } catch (err) {
        if (!mounted.current) return;
        set((d) => (d[key] ? { ...d, [key]: { ...d[key], saving: false, error: errorText(err, "Couldn't save. Please try again.") } } : d));
        if (statusChanged(err)) void loadReview();
        return;
      }
      // Re-fetch first, so the closed block shows the saved text, never the old one.
      await loadReview();
      if (!mounted.current) return;
      close(set, key, focusId);
      setAnnounce(done);
    } finally {
      inFlight.current.delete(key);
    }
  }

  async function deletePoint(p: Point, sub: Sub): Promise<boolean> {
    const key = `p:${p.id}`;
    setBlockErrors((e) => ({ ...e, [key]: "" }));
    try {
      await unwrap(api.DELETE("/api/admin/scheme-points/{point_id}", { params: { path: { point_id: p.id } } }));
    } catch (err) {
      if (!mounted.current) return false;
      setBlockErrors((e) => ({ ...e, [key]: errorText(err, "Couldn't delete this point.") }));
      if (statusChanged(err)) void loadReview();
      return false;
    }
    await loadReview();
    if (mounted.current) {
      setAnnounce(`Deleted ${p.code}.`);
      focusSoon(`add-${sub.id}`);
    }
    return true;
  }

  // --- paper actions --------------------------------------------------------------------------

  async function setPublished(publish: boolean): Promise<boolean> {
    setAlert("");
    try {
      const path = publish ? "/api/admin/papers/{paper_id}/publish" : "/api/admin/papers/{paper_id}/unpublish";
      await unwrap(api.POST(path, { params: { path: { paper_id: paperId } } }));
    } catch (err) {
      if (!mounted.current) return false;
      setAlert(errorText(err, publish ? "Couldn't publish this paper." : "Couldn't unpublish this paper."));
      if (statusChanged(err) || (err instanceof ApiError && err.code === "publish_blocked")) void loadReview();
      return false;
    }
    await loadReview();
    if (mounted.current) setAnnounce(publish ? "Published." : "Unpublished.");
    return true;
  }

  async function start(body: { questions?: number[]; confirm_replace: boolean }): Promise<boolean> {
    setAlert("");
    setStarting(true);
    try {
      await unwrap(api.POST("/api/admin/papers/{paper_id}/extract", { params: { path: { paper_id: paperId } }, body }));
      if (mounted.current) navigate("/admin");
      return true;
    } catch (err) {
      if (!mounted.current) return false;
      if (err instanceof ApiError && err.code === "confirmation_required") setConfirm(err.message);
      else {
        setAlert(errorText(err, "Couldn't start the extraction."));
        if (statusChanged(err)) void loadReview();
      }
      return false;
    } finally {
      if (mounted.current) setStarting(false);
    }
  }

  function chooseQuestion(n: number) {
    if (n === q) return;
    setSearchParams({ q: String(n) });
    setAnnounce(`Showing Question ${n}.`);
  }

  // --- render -----------------------------------------------------------------------------------

  if (load.status === "loading") return <FullPageMessage>Loading the extraction…</FullPageMessage>;
  if (load.status === "missing" || load.status === "error" || !review) {
    return (
      <div className="admin-page staff-page">
        <div className="card empty">
          <p role="alert">{load.status === "error" ? load.message : "This paper doesn't exist."}</p>
          {load.status === "error" && (
            <p>
              <button type="button" className="btn sm" onClick={() => void loadReview()}>
                Try again
              </button>
            </p>
          )}
          <p>
            <Link to="/admin">Back to Papers</Link>
          </p>
        </div>
      </div>
    );
  }

  const paper = review.paper;
  const label = paperLabel(paper);
  const status = paper.status;
  const editable = isEditable(status);
  const pagesLink = `/admin/papers/${paper.id}/pages`;
  const question = review.questions.find((x) => x.number === q) ?? null;
  const problemsFor = (n: number) => review.problems.filter((s) => problemQuestion(s) === n);

  function questionDirty(x: Question): boolean {
    if (x.id !== null && dirty(qd[`q:${x.id}`])) return true;
    return x.sub_questions.some(
      (s) => dirty(sd[`s:${s.id}`]) || dirty(pd[`new:${s.id}`]) || s.points.some((p) => dirty(pd[`p:${p.id}`])),
    );
  }

  function mark(x: Question): { sign: string; text: string } {
    if (x.id === null) return { sign: "—", text: "not extracted" };
    const problems = status === "needs_check" ? problemsFor(x.number).length : 0;
    if (problems > 0) return { sign: "✕", text: plural(problems, "problem") };
    const warnings = x.sub_questions.reduce((n, s) => n + s.extraction_warnings.length, 0);
    if (warnings > 0) return { sign: "⚠", text: plural(warnings, "warning") };
    return { sign: "", text: "no problems" };
  }

  // Header actions by status. Every ConfirmButton here is keyed by status: it stays on "Saving…"
  // after a successful action until it unmounts.
  let actions: JSX.Element | null = null;
  if (status === "needs_check") {
    actions = (
      <div className="row wrap">
        {review.problems.length === 0 ? (
          <ConfirmButton
            key={status}
            label="Publish paper"
            tone="primary"
            question={`Publish ${label}? Students can start it from the library.`}
            confirmLabel="Publish"
            onConfirm={() => setPublished(true)}
          />
        ) : (
          <>
            <button type="button" className="btn sm" disabled>
              Publish paper
            </button>
            <span className="small muted">Fix the problems first</span>
          </>
        )}
        <Link className="btn sm quiet" to={pagesLink}>
          Change pages
        </Link>
      </div>
    );
  } else if (status === "failed") {
    actions = (
      <div className="row wrap">
        <button type="button" className="btn sm" disabled={starting} onClick={() => void start({ confirm_replace: false })}>
          {starting ? "Starting…" : "Start again"}
        </button>
        <Link className="btn sm quiet" to={pagesLink}>
          Change pages
        </Link>
      </div>
    );
  } else if (status === "published" || status === "unpublished") {
    const published = status === "published";
    actions = (
      <ConfirmButton
        key={status}
        label={published ? "Unpublish" : "Publish again"}
        tone={published ? "quiet" : "primary"}
        question={
          published
            ? `Unpublish ${label}? Students can't start it any more; answers already given stay.`
            : `Publish ${label} again? Students can start it from the library.`
        }
        confirmLabel={published ? "Unpublish" : "Publish"}
        onConfirm={() => setPublished(!published)}
      />
    );
  }

  let body: JSX.Element;
  if (status === "extracting") {
    body = (
      <div className="card empty">
        <p>Extraction is running for this paper. It can't be checked until it finishes.</p>
        {paper.job?.progress && <p className="small">{paper.job.progress}</p>}
        <p>
          <Link to="/admin">Back to Papers</Link>
        </p>
      </div>
    );
  } else if (status === "needs_pages") {
    body = (
      <div className="card empty">
        <p>Some questions need pages: not assigned yet, or not found on the chosen pages.</p>
        <p>
          <Link className="btn sm" to={pagesLink}>
            Assign pages
          </Link>
        </p>
      </div>
    );
  } else {
    body = (
      <>
        {status === "failed" && (
          <p className="warnbox">
            {paper.job?.paused_for_budget
              ? "Stopped at the daily spending limit; Start again tomorrow."
              : paper.job?.error
                ? `Extraction stopped: ${paper.job.error}`
                : "Extraction stopped."}
          </p>
        )}
        {(status === "published" || status === "unpublished") && (
          <p className="note">Published papers can't be changed. Unpublish hides it from students; its content stays as it is.</p>
        )}
        {confirm && (
          <div className="card confirm-start">
            <p className="small flag">{confirm}</p>
            <ConfirmButton
              label="Confirm and start"
              tone="primary"
              question="Start the extraction and rebuild these questions?"
              confirmLabel="Start"
              onConfirm={() => start({ confirm_replace: true })}
            />
          </div>
        )}
        {review.problems.length > 0 && (
          <div className="card problems">
            {status === "failed" ? (
              <p className="small">{plural(review.problems.length, "problem")}; Start again first.</p>
            ) : (
              <>
                <p className="small">
                  <b>
                    {plural(review.problems.length, "problem")} {review.problems.length === 1 ? "blocks" : "block"} publishing
                  </b>
                </p>
                <ul className="small">
                  {review.problems.map((s, i) => (
                    <li key={i}>{s}</li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
        {review.warnings.length > 0 && (
          <div className="note">
            <b>To check (doesn't block publishing)</b>
            <ul>
              {review.warnings.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ul>
          </div>
        )}

        <nav className="qnav" aria-label="Questions">
          {review.questions.map((x) => {
            const m = mark(x);
            const unsaved = questionDirty(x);
            return (
              <button
                key={x.number}
                type="button"
                className={x.number === q ? "on" : undefined}
                aria-current={x.number === q ? "true" : undefined}
                aria-label={`Question ${x.number}: ${m.text}${unsaved ? ", unsaved changes" : ""}`}
                onClick={() => chooseQuestion(x.number)}
              >
                Q{x.number}
                {m.sign && <span className="qmark"> {m.sign}</span>}
                {unsaved && <span className="qmark"> •</span>}
              </button>
            );
          })}
        </nav>

        {question && (
          <div className="check-grid">
            <section className="check-editor" aria-label={`Question ${question.number}`}>
              {renderQuestion(question)}
            </section>
            <section className="scans" aria-label="Scans">
              {renderScans(question)}
            </section>
          </div>
        )}
      </>
    );
  }

  function renderScans(x: Question) {
    const pages = scan.kind === "question" ? x.question_pages : x.scheme_pages;
    const index = Math.min(scan.index, Math.max(pages.length - 1, 0));
    const page = pages[index];
    const tabLabel = (k: Kind) => {
      const ps = k === "question" ? x.question_pages : x.scheme_pages;
      return `${PDF_NAME[k]} (${ps.length === 0 ? "no pages" : `${ps.length === 1 ? "page" : "pages"} ${ranges(ps)}`})`;
    };
    const go = (i: number) => {
      setScan({ kind: scan.kind, index: i, attempt: 0, failed: false });
      setAnnounce(`${PDF_NAME[scan.kind]}, page ${i + 1} of ${pages.length}.`);
    };
    return (
      <>
        <div className="subtabs" role="group" aria-label="Which PDF">
          {(["question", "scheme"] as Kind[]).map((k) => (
            <button
              key={k}
              type="button"
              className={k === scan.kind ? "on" : undefined}
              aria-pressed={k === scan.kind}
              onClick={() => k !== scan.kind && setScan({ kind: k, index: 0, attempt: 0, failed: false })}
            >
              {tabLabel(k)}
            </button>
          ))}
        </div>
        {pages.length === 0 ? (
          <p className="small muted">No pages are assigned to this question.</p>
        ) : (
          <>
            <div className="row scan-nav">
              <button type="button" className="btn sm quiet" aria-label="Previous page" disabled={index === 0} onClick={() => go(index - 1)}>
                ◀
              </button>
              <span className="small">
                Page {page} · {index + 1} of {pages.length}
              </span>
              <button
                type="button"
                className="btn sm quiet"
                aria-label="Next page"
                disabled={index >= pages.length - 1}
                onClick={() => go(index + 1)}
              >
                ▶
              </button>
            </div>
            {scan.failed ? (
              <div className="card empty">
                <p className="small">Couldn't load this page. The server may be busy rendering it.</p>
                <button type="button" className="btn sm" onClick={() => setScan({ ...scan, attempt: scan.attempt + 1, failed: false })}>
                  Try again
                </button>
              </div>
            ) : (
              <img
                key={`${scan.kind}-${page}-${scan.attempt}`}
                className="scan-img"
                src={`/api/admin/papers/${paper.id}/pages/${scan.kind}/${page}?size=full${scan.attempt ? `&attempt=${scan.attempt}` : ""}`}
                alt={`${PDF_NAME[scan.kind]}, page ${page}`}
                onError={() => setScan((s) => ({ ...s, failed: true }))}
              />
            )}
          </>
        )}
      </>
    );
  }

  function renderQuestion(x: Question) {
    const showRuns = !(x.question_run.state === "missing" && x.scheme_run.state === "missing" && x.id !== null);
    const runTone = (r: Run) => (r.state === "done" ? undefined : "warn-text");
    const mine = status === "needs_check" ? problemsFor(x.number) : [];
    return (
      <>
        <div className="row wrap between">
          <h2>Question {x.number}</h2>
          {status === "needs_check" && review!.incomplete.length === 0 && x.id !== null && (
            <ConfirmButton
              key={`re-${x.number}`}
              label={`Re-extract Q${x.number}`}
              tone="quiet"
              question={`Re-extract Question ${x.number}? Its draft is rebuilt and your corrections to it are lost.`}
              confirmLabel="Re-extract"
              onConfirm={() => start({ questions: [x.number], confirm_replace: true })}
            />
          )}
        </div>
        {showRuns && (
          <p className="small">
            Question paper: <span className={runTone(x.question_run)}>{runWord(x.question_run)}</span> · Answer scheme:{" "}
            <span className={runTone(x.scheme_run)}>{runWord(x.scheme_run)}</span>
          </p>
        )}
        {mine.length > 0 && (
          <div className="card problems">
            <ul className="small">
              {mine.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ul>
          </div>
        )}
        {x.id === null ? (
          <p className="card empty">Not extracted yet.</p>
        ) : (
          <>
            {renderQuestionText(x, x.id)}
            {x.sub_questions.map((s) => renderSub(x, s))}
          </>
        )}
      </>
    );
  }

  function renderQuestionText(x: Question, id: number) {
    const key = `q:${id}`;
    const d = qd[key];
    const edit = `edit-q-${id}`;
    if (!d) {
      return (
        <div className="card block">
          <div className="field-row">
            <span>Question text</span>
            <span className="pre">{x.stem ?? "—"}</span>
          </div>
          <div className="field-row">
            <span>Diagram</span>
            <span className="pre">{x.diagram_description || "—"}</span>
          </div>
          {editable && (
            <button id={edit} type="button" className="btn sm quiet" onClick={() => open(setQd, key, qForm(x), `f-${key}`)}>
              Edit question text
            </button>
          )}
        </div>
      );
    }
    const req = questionBody(d.base, d.form);
    const submit = (e: FormEvent) => {
      e.preventDefault();
      if (d.saving || Object.keys(req).length === 0) return;
      void save(
        setQd,
        key,
        () => unwrap(api.PATCH("/api/admin/questions/{question_id}", { params: { path: { question_id: id } }, body: req })),
        `Saved Question ${x.number} text.`,
        edit,
      );
    };
    return (
      <form className="card block" onSubmit={submit} aria-label={`Question ${x.number} text`}>
        <label className="field">
          <span>Question text</span>
          <textarea id={`f-${key}`} required maxLength={10000} value={d.form.stem} onChange={(e) => change(setQd, key, { stem: e.target.value })} />
        </label>
        <label className="field">
          <span>Diagram description (empty clears it)</span>
          <textarea maxLength={20000} value={d.form.diagram} onChange={(e) => change(setQd, key, { diagram: e.target.value })} />
        </label>
        {formButtons(d, Object.keys(req).length === 0, () => close(setQd, key, edit))}
      </form>
    );
  }

  function formButtons<F>(d: Draft<F>, nothing: boolean, cancel: () => void) {
    return (
      <>
        <p className="flag small" role="alert">
          {d.error}
        </p>
        <div className="row">
          <button type="submit" className="btn sm" disabled={d.saving || nothing}>
            {d.saving ? "Saving…" : "Save"}
          </button>
          <button type="button" className="btn sm quiet" disabled={d.saving} onClick={cancel}>
            Cancel
          </button>
        </div>
      </>
    );
  }

  function renderSub(x: Question, s: Sub) {
    const name = partName(x.number, s.label);
    const hasResults = x.question_run.result !== null && x.scheme_run.result !== null;
    return (
      <article key={s.id} className="card sub-card" aria-label={`Part ${name}`}>
        <h3>
          {name} · {s.marks === null ? "marks missing" : plural(s.marks, "mark")}
        </h3>
        {s.extraction_warnings.length > 0 && (
          <div className="warnbox">
            <ul>
              {s.extraction_warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          </div>
        )}
        {renderSettings(s, name)}
        <h4>Points</h4>
        {s.points.length === 0 && <p className="small muted">No points yet.</p>}
        {s.points.map((p) => renderPoint(s, p, name, hasResults))}
        {editable && renderNewPoint(s, name)}
      </article>
    );
  }

  function ruleText(s: Sub): string {
    return s.rule.type === "all" ? "All points" : `Any ${s.rule.n ?? "?"} points`;
  }

  function renderSettings(s: Sub, name: string) {
    const key = `s:${s.id}`;
    const d = sd[key];
    const edit = `edit-s-${s.id}`;
    if (!d) {
      return (
        <div className="block">
          <div className="field-row">
            <span>Prompt</span>
            <span className="pre">{s.prompt}</span>
          </div>
          <div className="field-row">
            <span>Marks</span>
            <span>{s.marks ?? "missing"}</span>
          </div>
          <div className="field-row">
            <span>Task</span>
            <span>
              {s.task} · {ANSWER_TYPES[s.answer_type]}
            </span>
          </div>
          <div className="field-row">
            <span>Scheme kind</span>
            <span>{SCHEME_KINDS[s.scheme_kind]}</span>
          </div>
          <div className="field-row">
            <span>Rule</span>
            <span>{ruleText(s)}</span>
          </div>
          <div className="field-row">
            <span>Accept / reject</span>
            <span>
              {s.notes.length === 0
                ? "None"
                : s.notes.map((n, i) => (
                    <span key={i} className="note-line">
                      {n.kind === "accept" ? "Accept" : "Reject"}
                      {n.point_id ? ` (${n.point_id})` : ""}: {n.text}
                    </span>
                  ))}
            </span>
          </div>
          {editable && (
            <button id={edit} type="button" className="btn sm quiet" onClick={() => open(setSd, key, sForm(s), `f-${key}`)}>
              Edit {name} settings
            </button>
          )}
        </div>
      );
    }
    const f = d.form;
    const req = subBody(d.base, f);
    const codes = s.points.map((p) => p.code);
    const setNotes = (notes: NoteRow[]) => change(setSd, key, { notes });
    const submit = (e: FormEvent) => {
      e.preventDefault();
      if (d.saving || Object.keys(req).length === 0) return;
      void save(
        setSd,
        key,
        () => unwrap(api.PATCH("/api/admin/sub-questions/{sub_question_id}", { params: { path: { sub_question_id: s.id } }, body: req })),
        `Saved ${name} settings.`,
        edit,
      );
    };
    return (
      <form className="block" onSubmit={submit} aria-label={`${name} settings`}>
        <label className="field">
          <span>Prompt</span>
          <textarea id={`f-${key}`} required maxLength={5000} value={f.prompt} onChange={(e) => change(setSd, key, { prompt: e.target.value })} />
        </label>
        <div className="form-grid">
          <label className="field">
            <span>Marks</span>
            <input type="number" min={1} max={20} value={f.marks} onChange={(e) => change(setSd, key, { marks: e.target.value })} />
          </label>
          <label className="field">
            <span>Task</span>
            <input type="text" required maxLength={20} value={f.task} onChange={(e) => change(setSd, key, { task: e.target.value })} />
          </label>
          <label className="field">
            <span>Answer type</span>
            <select value={f.answerType} onChange={(e) => change(setSd, key, { answerType: e.target.value as AnswerType })}>
              {(Object.keys(ANSWER_TYPES) as AnswerType[]).map((t) => (
                <option key={t} value={t}>
                  {ANSWER_TYPES[t]}
                </option>
              ))}
            </select>
          </label>
        </div>
        <label className="field">
          <span>Scheme kind</span>
          <select value={f.schemeKind} onChange={(e) => change(setSd, key, { schemeKind: e.target.value as SchemeKind })}>
            {(Object.keys(SCHEME_KINDS) as SchemeKind[]).map((k) => (
              <option key={k} value={k}>
                {SCHEME_KINDS[k]}
              </option>
            ))}
          </select>
        </label>
        <div className="form-grid">
          <label className="field">
            <span>Rule</span>
            <select value={f.ruleType} onChange={(e) => change(setSd, key, { ruleType: e.target.value as "all" | "any_n" })}>
              <option value="all">All points</option>
              <option value="any_n">Any n points</option>
            </select>
          </label>
          {f.ruleType === "any_n" && (
            <label className="field">
              <span>n</span>
              <input type="number" required min={1} max={20} value={f.ruleN} onChange={(e) => change(setSd, key, { ruleN: e.target.value })} />
            </label>
          )}
        </div>
        <fieldset className="notes-rows">
          <legend className="small">
            <b>Accept / reject notes</b>
          </legend>
          {f.notes.length === 0 && <p className="small muted">None.</p>}
          {f.notes.map((n, i) => {
            const set = (patch: Partial<NoteRow>) => setNotes(f.notes.map((m, j) => (j === i ? { ...m, ...patch } : m)));
            return (
              <div key={i} className="note-row">
                <select aria-label={`Note ${i + 1} kind`} value={n.kind} onChange={(e) => set({ kind: e.target.value as "accept" | "reject" })}>
                  <option value="accept">Accept</option>
                  <option value="reject">Reject</option>
                </select>
                <select aria-label={`Note ${i + 1} point`} value={n.point} onChange={(e) => set({ point: e.target.value })}>
                  <option value="">Whole part</option>
                  {codes.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                  {n.point !== "" && !codes.includes(n.point) && <option value={n.point}>{n.point}</option>}
                </select>
                <input type="text" aria-label={`Note ${i + 1} text`} maxLength={1000} value={n.text} onChange={(e) => set({ text: e.target.value })} />
                <button type="button" className="btn sm quiet" onClick={() => setNotes(f.notes.filter((_, j) => j !== i))}>
                  Remove
                </button>
              </div>
            );
          })}
          <button type="button" className="btn sm quiet" onClick={() => setNotes([...f.notes, { kind: "accept", point: "", text: "" }])}>
            + Add note
          </button>
        </fieldset>
        {formButtons(d, Object.keys(req).length === 0, () => close(setSd, key, edit))}
      </form>
    );
  }

  function pointFields(key: string, f: PForm, s: Sub, own: string, showPair: boolean) {
    const others = s.points.map((p) => p.code).filter((c) => c !== own);
    return (
      <>
        <div className="form-grid">
          <label className="field">
            <span>Code</span>
            <input
              id={`f-${key}`}
              type="text"
              required
              pattern={CODE_PATTERN}
              title="Like P1, F2 or D1"
              maxLength={4}
              value={f.code}
              onChange={(e) => change(setPd, key, { code: e.target.value.toUpperCase() })}
            />
          </label>
          {showPair && (
            <label className="field">
              <span>Pair (F + P)</span>
              <select value={f.pair} onChange={(e) => change(setPd, key, { pair: e.target.value })}>
                <option value="">None</option>
                {others.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
                {f.pair !== "" && !others.includes(f.pair) && <option value={f.pair}>{f.pair}</option>}
              </select>
            </label>
          )}
        </div>
        <label className="field">
          <span>Text</span>
          <textarea required maxLength={5000} value={f.text} onChange={(e) => change(setPd, key, { text: e.target.value })} />
        </label>
        <label className="field">
          <span>Alternatives (one per line)</span>
          <textarea value={f.alternatives} onChange={(e) => change(setPd, key, { alternatives: e.target.value })} />
        </label>
        <label className="field">
          <span>Key terms (one per line)</span>
          <textarea value={f.terms} onChange={(e) => change(setPd, key, { terms: e.target.value })} />
        </label>
      </>
    );
  }

  function renderPoint(s: Sub, p: Point, name: string, hasResults: boolean) {
    const key = `p:${p.id}`;
    const d = pd[key];
    const edit = `edit-p-${p.id}`;
    const printed = p.printed_text ?? (hasResults ? null : undefined);
    const printedSide =
      printed === undefined ? null : (
        <div className="printed">
          <span className="small muted">Printed:</span> {printed ?? <span className="muted">Added or renamed here</span>}
        </div>
      );
    if (!d) {
      return (
        <div key={p.id} className="check-point">
          <div>
            <p>
              <b className="code">{p.code}</b> {p.text}
              {p.alternatives.length > 0 && <span className="muted"> · or: {p.alternatives.join(" / ")}</span>}
              {p.mandatory_terms.length > 0 && <span className="muted"> · key terms: {p.mandatory_terms.join(", ")}</span>}
              {p.pair && <span className="muted"> · pairs with {p.pair}</span>}
            </p>
            <p className="flag small" role="alert">
              {blockErrors[key]}
            </p>
            {editable && (
              <div className="row">
                <button id={edit} type="button" className="btn sm quiet" onClick={() => open(setPd, key, pForm(p), `f-${key}`)}>
                  Edit {p.code}
                </button>
                <ConfirmButton
                  key={`del-${p.id}`}
                  label={`Delete ${p.code}`}
                  tone="quiet"
                  question={`Delete ${p.code} from ${name}?`}
                  confirmLabel="Delete"
                  onConfirm={() => deletePoint(p, s)}
                />
              </div>
            )}
          </div>
          {printedSide}
        </div>
      );
    }
    const req = pointBody(d.base, d.form);
    const submit = (e: FormEvent) => {
      e.preventDefault();
      if (d.saving || Object.keys(req).length === 0) return;
      void save(
        setPd,
        key,
        () => unwrap(api.PATCH("/api/admin/scheme-points/{point_id}", { params: { path: { point_id: p.id } }, body: req })),
        `Saved ${d.form.code.trim() || p.code} in ${name}.`,
        edit,
      );
    };
    return (
      <form key={p.id} className="check-point editing" onSubmit={submit} aria-label={`${p.code} of ${name}`}>
        <div>
          {pointFields(key, d.form, s, p.code, s.scheme_kind === "f_plus_p" || p.pair !== null)}
          {formButtons(d, Object.keys(req).length === 0, () => close(setPd, key, edit))}
        </div>
        {printedSide}
      </form>
    );
  }

  function renderNewPoint(s: Sub, name: string) {
    const key = `new:${s.id}`;
    const d = pd[key];
    const add = `add-${s.id}`;
    if (!d) {
      return (
        <button
          id={add}
          type="button"
          className="btn sm quiet add-point"
          onClick={() => open(setPd, key, { code: nextCode(s.points), text: "", alternatives: "", terms: "", pair: "" }, `f-${key}`)}
        >
          + Add point
        </button>
      );
    }
    const submit = (e: FormEvent) => {
      e.preventDefault();
      if (d.saving) return;
      const req = newPointBody(d.form);
      void save(
        setPd,
        key,
        () =>
          unwrap(api.POST("/api/admin/sub-questions/{sub_question_id}/scheme-points", { params: { path: { sub_question_id: s.id } }, body: req })),
        `Added ${req.code} to ${name}.`,
        add,
      );
    };
    return (
      <form className="check-point editing" onSubmit={submit} aria-label={`New point for ${name}`}>
        <div>
          {pointFields(key, d.form, s, "", s.scheme_kind === "f_plus_p")}
          {formButtons(d, d.form.text.trim() === "", () => close(setPd, key, add))}
        </div>
      </form>
    );
  }

  return (
    <div className="admin-page staff-page extraction-check">
      <p className="small">
        <Link to="/admin">← Papers</Link>
      </p>
      <div className="row wrap between">
        <div>
          <h1>Extraction check</h1>
          <p className="sub">
            {label} <span className={STATUS[status].tone}>{STATUS[status].label}</span>
          </p>
        </div>
        {actions}
      </div>

      <p className="flag" role="alert">
        {alert}
      </p>
      <p className="small" role="status">
        {announce}
      </p>

      {body}
    </div>
  );
}
