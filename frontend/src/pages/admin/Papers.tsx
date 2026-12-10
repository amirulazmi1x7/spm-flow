// Papers (spec: docs/plans/admin-papers.md, screens 11 and 12): every paper with where it is in
// the flow (upload → assign pages → extraction → check → publish), and the upload form.
// Route: /admin
import { FormEvent, useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { shortDate, utc } from "../../components/time";
import { ConfirmButton } from "./ConfirmButton";

type Paper = Schemas["AdminPaper"];

const MAX_PDF_BYTES = 50 * 1024 * 1024;

/** "Kelantan 2026 · 4551/2" */
function paperLabel(p: Paper): string {
  return `${p.source} ${p.year} · ${p.paper_code}`;
}

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

const STATUS: Record<Paper["status"], { label: string; tone: string }> = {
  needs_pages: { label: "Needs pages", tone: "pill info" },
  extracting: { label: "Extracting…", tone: "pill info" },
  needs_check: { label: "Needs check", tone: "pill warn" },
  failed: { label: "Extraction stopped", tone: "pill bad" },
  published: { label: "Published", tone: "pill ok" },
  unpublished: { label: "Unpublished", tone: "pill" },
};

function details(p: Paper): string {
  const marks = p.total_marks !== null ? ` · ${p.total_marks} marks` : "";
  switch (p.status) {
    case "needs_pages":
      return `${p.question_page_count} + ${p.scheme_page_count} pages · ${
        p.job === null ? "pages not assigned yet" : "some questions weren't found on their pages"
      }`;
    case "extracting":
      return p.job?.progress ?? "Waiting to start…";
    case "needs_check":
      return "Extracted · check it before publishing";
    case "failed":
      if (p.job?.paused_for_budget) return "Daily spending limit reached. Start it again tomorrow from the paper.";
      if (p.job?.error) return `Stopped (${p.job.error}). Open the paper for details.`;
      return "Extraction stopped. Open the paper for details.";
    case "published":
      return (p.published_at ? `Published ${shortDate(utc(p.published_at))}` : "Published") + marks;
    case "unpublished":
      return `Hidden from students${marks}`;
  }
}

export default function Papers() {
  const [load, setLoad] = useState<{ status: "loading" } | { status: "error"; message: string } | { status: "ok"; papers: Paper[] }>({
    status: "loading",
  });
  const [reload, setReload] = useState(0);
  const [alert, setAlert] = useState("");
  const [notice, setNotice] = useState("");
  const statusLine = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    let cancelled = false;
    // A re-fetch keeps the list on screen until the new one arrives; a failed one keeps the old list.
    unwrap(api.GET("/api/admin/papers"))
      .then((papers) => !cancelled && setLoad({ status: "ok", papers }))
      .catch(
        (err) =>
          !cancelled &&
          setLoad((l) => (l.status === "ok" ? l : { status: "error", message: errorText(err, "Couldn't load the papers.") })),
      );
    return () => {
      cancelled = true;
    };
  }, [reload]);

  // While any paper is extracting, re-fetch the list every 3 s.
  const extracting = load.status === "ok" && load.papers.some((p) => p.status === "extracting");
  useEffect(() => {
    if (!extracting) return;
    const timer = setInterval(() => setReload((n) => n + 1), 3000);
    return () => clearInterval(timer);
  }, [extracting]);

  async function change(p: Paper, action: "publish" | "unpublish"): Promise<boolean> {
    setAlert("");
    setNotice("");
    try {
      const updated = await unwrap(api.POST(`/api/admin/papers/{paper_id}/${action}`, { params: { path: { paper_id: p.id } } }));
      setLoad((l) => (l.status === "ok" ? { ...l, papers: l.papers.map((x) => (x.id === updated.id ? updated : x)) } : l));
      setNotice(action === "unpublish" ? `Unpublished ${paperLabel(updated)}.` : `Published ${paperLabel(updated)} again.`);
      setTimeout(() => statusLine.current?.focus(), 0);
      return true;
    } catch (err) {
      setAlert(errorText(err, "Couldn't change this paper."));
      if (err instanceof ApiError && (err.status === 409 || err.status === 422)) setReload((n) => n + 1);
      return false;
    }
  }

  if (load.status === "loading") return <FullPageMessage>Loading papers…</FullPageMessage>;
  if (load.status === "error") {
    return (
      <div className="card empty">
        <p role="alert">{load.message}</p>
      </div>
    );
  }

  return (
    <div className="admin-page staff-page">
      <h1>Papers</h1>
      <p className="sub">
        Upload a trial paper and its answer scheme, assign its pages, then check what the AI extracted before students can see it.
      </p>

      <p className="flag" role="alert">
        {alert}
      </p>
      <p ref={statusLine} className="small" role="status" tabIndex={-1}>
        {notice}
      </p>

      {load.papers.length === 0 ? (
        <div className="card empty">
          <p>No papers yet. Upload one below.</p>
        </div>
      ) : (
        <div className="card table-scroll">
          <table className="list admin-table">
            <caption className="visually-hidden">Papers</caption>
            <thead>
              <tr>
                <th scope="col">Paper</th>
                <th scope="col">Status</th>
                <th scope="col">Details</th>
                <th scope="col">
                  <span className="visually-hidden">Action</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {load.papers.map((p) => (
                <tr key={p.id}>
                  <td>
                    <b>{paperLabel(p)}</b>
                    <div className="tiny muted">Uploaded {shortDate(utc(p.created_at))}</div>
                  </td>
                  <td>
                    <span className={STATUS[p.status].tone}>{STATUS[p.status].label}</span>
                  </td>
                  <td className="small">{details(p)}</td>
                  <td>
                    <PaperActions p={p} onChange={(action) => change(p, action)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <UploadForm onMaybeAdded={() => setReload((n) => n + 1)} />
    </div>
  );
}

function PaperActions({ p, onChange }: { p: Paper; onChange: (action: "publish" | "unpublish") => Promise<boolean> }) {
  const open = `/admin/papers/${p.id}`;
  switch (p.status) {
    case "needs_pages":
      return (
        <Link className="btn sm" to={`${open}/pages`}>
          Assign pages
        </Link>
      );
    case "extracting":
      return null;
    case "needs_check":
      return (
        <Link className="btn sm" to={open}>
          Check
        </Link>
      );
    case "failed":
      return (
        <Link className="btn sm quiet" to={open}>
          Open
        </Link>
      );
    case "published":
    case "unpublished": {
      const published = p.status === "published";
      return (
        <div className="row">
          <Link className="btn sm quiet" to={open}>
            Open
          </Link>
          {/* Keyed by status: the row is replaced in place, and ConfirmButton only leaves
              "Saving…" on failure, so a new status needs a new button. */}
          <ConfirmButton
            key={p.status}
            label={published ? "Unpublish" : "Publish again"}
            tone={published ? "quiet" : "primary"}
            question={
              published
                ? `Unpublish ${paperLabel(p)}? Students can't start it any more; answers already given stay.`
                : `Publish ${paperLabel(p)} again? Students can start it from the library.`
            }
            confirmLabel={published ? "Unpublish" : "Publish"}
            onConfirm={() => onChange(published ? "unpublish" : "publish")}
          />
        </div>
      );
    }
  }
}

function UploadForm({ onMaybeAdded }: { onMaybeAdded: () => void }) {
  const navigate = useNavigate();
  const [source, setSource] = useState("");
  const [year, setYear] = useState(String(new Date().getFullYear()));
  const [paperCode, setPaperCode] = useState("4551/2");
  const [totalMarks, setTotalMarks] = useState("60");
  const [questionPdf, setQuestionPdf] = useState<File | null>(null);
  const [schemePdf, setSchemePdf] = useState<File | null>(null);
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const statusLine = useRef<HTMLParagraphElement>(null);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  // While sending: count the seconds, and keep focus on the status line (the button is disabled).
  useEffect(() => {
    if (!sending) return;
    statusLine.current?.focus();
    setSeconds(0);
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [sending]);

  /** Clear, then set in the next tick, so the same message twice is announced again. */
  function showError(message: string) {
    setError("");
    setTimeout(() => mounted.current && setError(message), 0);
  }

  function check(): string | null {
    const y = year.trim();
    const m = totalMarks.trim();
    if (!source.trim()) return "Enter the state or source.";
    if (!/^\d+$/.test(y) || Number(y) < 2000 || Number(y) > 2100) return "Enter a year between 2000 and 2100.";
    if (!paperCode.trim()) return "Enter the paper code.";
    if (!/^\d+$/.test(m) || Number(m) < 1 || Number(m) > 200) return "Total marks must be between 1 and 200.";
    if (!questionPdf) return "Choose the question paper PDF.";
    if (!schemePdf) return "Choose the answer scheme PDF.";
    for (const f of [questionPdf, schemePdf]) if (f.size > MAX_PDF_BYTES) return `${f.name} is larger than 50 MB.`;
    return null;
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    const problem = check();
    if (problem) {
      showError(problem);
      return;
    }
    setError("");
    const body = new FormData();
    body.append("source", source.trim());
    body.append("year", year.trim());
    body.append("paper_code", paperCode.trim());
    body.append("total_marks", totalMarks.trim());
    body.append("question_pdf", questionPdf!);
    body.append("scheme_pdf", schemePdf!);
    setSending(true);
    try {
      // openapi-fetch sends a FormData body as is; the browser sets the multipart boundary.
      const paper = await unwrap(api.POST("/api/admin/papers", { body: body as never }));
      if (mounted.current) navigate(`/admin/papers/${paper.id}/pages`);
    } catch (err) {
      if (!mounted.current) return;
      let message = errorText(err, "Couldn't upload the paper.");
      if (err instanceof ApiError && (err.status === 0 || err.status >= 500)) {
        // A timeout or dropped connection: the server may have finished anyway.
        message += " It may still have been added; check the list above.";
        onMaybeAdded();
      }
      setSending(false);
      showError(message);
    }
  }

  const previewYear = year.trim() || "(year)";

  return (
    <section aria-labelledby="upload-paper">
      <h2 id="upload-paper">Upload a paper</h2>
      <div className="card">
        <form noValidate onSubmit={submit}>
          <fieldset disabled={sending}>
            <div className="upload-grid">
              <label className="field">
                <span>State / source</span>
                <input type="text" maxLength={100} placeholder="e.g. Kelantan" value={source} onChange={(e) => setSource(e.target.value)} />
              </label>
              <label className="field">
                <span>Year</span>
                <input type="number" min={2000} max={2100} value={year} onChange={(e) => setYear(e.target.value)} />
              </label>
              <label className="field">
                <span>Question paper (PDF)</span>
                <input type="file" accept="application/pdf,.pdf" onChange={(e) => setQuestionPdf(e.target.files?.[0] ?? null)} />
              </label>
              <label className="field">
                <span>Answer scheme (PDF)</span>
                <input type="file" accept="application/pdf,.pdf" onChange={(e) => setSchemePdf(e.target.files?.[0] ?? null)} />
              </label>
            </div>
            <details>
              <summary className="small">Other settings</summary>
              <div className="upload-grid">
                <label className="field">
                  <span>Paper code</span>
                  <input type="text" maxLength={20} value={paperCode} onChange={(e) => setPaperCode(e.target.value)} />
                </label>
                <label className="field">
                  <span>Total marks</span>
                  <input type="number" min={1} max={200} value={totalMarks} onChange={(e) => setTotalMarks(e.target.value)} />
                </label>
              </div>
            </details>
            {source.trim() && (
              <p className="small muted">
                Will be added as: <b>{`${source.trim()} ${previewYear} · ${paperCode.trim()}`}</b>. A paper can't be renamed or deleted
                later, so check it.
              </p>
            )}
            <button type="submit" className="btn">
              {sending ? `Uploading… ${seconds} s` : "Upload"}
            </button>
          </fieldset>
          <p ref={statusLine} className="small muted" role="status" tabIndex={-1}>
            {sending
              ? "The server checks both PDFs and prepares page previews. This can take up to a minute; keep this page open."
              : ""}
          </p>
          <p className="flag" role="alert">
            {error}
          </p>
        </form>
      </div>
    </section>
  );
}
