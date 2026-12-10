// Accepted wordings (spec: docs/plans/admin-wordings-teachers.md, screen 14): wordings teachers
// suggested when awarding a point. Approved ones are accepted by the marker for that point.
// Route: /admin/wordings (?status=approved | rejected for the decided tabs)
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { shortDate, shortDateTime, utc } from "../../components/time";
import { ConfirmButton } from "./ConfirmButton";

type Wording = Schemas["AcceptedWordingOut"];
type Status = "pending" | "approved" | "rejected";

const TABS: { status: Status; label: string; to: string; empty: string }[] = [
  { status: "pending", label: "Pending", to: "/admin/wordings", empty: "No wordings waiting. Teachers suggest them when they award a point." },
  { status: "approved", label: "Approved", to: "/admin/wordings?status=approved", empty: "No approved wordings yet." },
  { status: "rejected", label: "Rejected", to: "/admin/wordings?status=rejected", empty: "No rejected wordings." },
];

/** "1c F1" */
function pointLabel(p: Wording["point"]): string {
  return `${p.question_number}${p.sub_question_label} ${p.code}`;
}

/** One line, at most 40 characters, for confirm questions and notices. */
function short(text: string): string {
  const one = text.replace(/\s+/g, " ").trim();
  return one.length > 40 ? `${one.slice(0, 40).trimEnd()}…` : one;
}

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

export default function AcceptedWordings() {
  const [params] = useSearchParams();
  const raw = params.get("status");
  const tab: Status = raw === "approved" || raw === "rejected" ? raw : "pending";
  const [load, setLoad] = useState<{ status: "loading" } | { status: "error"; message: string } | { status: "ok"; items: Wording[] }>({
    status: "loading",
  });
  const [reload, setReload] = useState(0);
  const [alert, setAlert] = useState("");
  const [notice, setNotice] = useState("");
  const statusLine = useRef<HTMLParagraphElement>(null);
  const shownTab = useRef<Status | null>(null);

  useEffect(() => {
    let cancelled = false;
    if (shownTab.current !== tab) {
      // A new tab: drop the old list (and its buttons) and the old messages.
      shownTab.current = tab;
      setLoad({ status: "loading" });
      setAlert("");
      setNotice("");
    }
    unwrap(api.GET("/api/admin/accepted-wordings", { params: { query: { status: tab } } }))
      .then((items) => !cancelled && setLoad({ status: "ok", items }))
      .catch((err) => !cancelled && setLoad({ status: "error", message: errorText(err, "Couldn't load the wordings.") }));
    return () => {
      cancelled = true;
    };
  }, [tab, reload]);

  function remove(id: number) {
    setLoad((l) => (l.status === "ok" ? { ...l, items: l.items.filter((w) => w.id !== id) } : l));
  }

  async function decide(w: Wording, decision: "approve" | "reject"): Promise<boolean> {
    setAlert("");
    setNotice("");
    try {
      await unwrap(
        api.POST("/api/admin/accepted-wordings/{wording_id}/decision", { params: { path: { wording_id: w.id } }, body: { decision } }),
      );
      remove(w.id);
      setNotice(`${decision === "approve" ? "Approved" : "Rejected"} "${short(w.wording)}" for ${pointLabel(w.point)}.`);
      setTimeout(() => statusLine.current?.focus(), 0);
      return true;
    } catch (err) {
      setAlert(errorText(err, "Couldn't save the decision."));
      if (err instanceof ApiError && err.code === "already_decided") setReload((n) => n + 1);
      else if (err instanceof ApiError && err.status === 404) remove(w.id);
      return false;
    }
  }

  const current = TABS.find((t) => t.status === tab)!;

  return (
    <div className="admin-page staff-read">
      <h1>Accepted wordings</h1>
      <p className="sub">
        Teachers suggest these when they award a point. Approved wordings are accepted by the marker for that point from then on;
        answers already marked don't change.
      </p>

      <nav className="subtabs" aria-label="Wording status">
        {TABS.map((t) => (
          <Link key={t.status} to={t.to} className={t.status === tab ? "on" : undefined} aria-current={t.status === tab ? "page" : undefined}>
            {t.label}
          </Link>
        ))}
      </nav>

      <p className="flag" role="alert">
        {alert}
      </p>
      <p ref={statusLine} className="small" role="status" tabIndex={-1}>
        {notice}
      </p>

      {load.status === "loading" ? (
        <p className="muted">Loading wordings…</p>
      ) : load.status === "error" ? (
        <div className="card empty">
          <p>{load.message}</p>
        </div>
      ) : load.items.length === 0 ? (
        <div className="card empty">
          <p>{current.empty}</p>
        </div>
      ) : (
        <ul className="wording-list">
          {load.items.map((w) => (
            <WordingCard key={w.id} w={w} onDecide={(d) => decide(w, d)} />
          ))}
        </ul>
      )}
    </div>
  );
}

function WordingCard({ w, onDecide }: { w: Wording; onDecide: (d: "approve" | "reject") => Promise<boolean> }) {
  const p = w.point;
  return (
    <li className="card">
      <b>
        {p.paper.source} {p.paper.year} · {pointLabel(p)}
      </b>
      <div className="compare">
        <div>
          <div className="tiny muted">Printed wording</div>
          <div className="compare-val">{p.text}</div>
        </div>
        <div>
          <div className="tiny muted">Suggested wording</div>
          <div className="compare-val">{w.wording}</div>
        </div>
      </div>
      <details>
        <summary className="small">Question</summary>
        <p className="small prompt">{p.sub_question_prompt}</p>
      </details>
      <p className="small muted">
        Suggested by {w.suggested_by_email ?? "a teacher (account removed)"} on {shortDateTime(utc(w.created_at))}
        {w.review_request_id !== null && <> · from review request #{w.review_request_id}</>}
        {w.status !== "pending" && w.decided_at && (
          <>
            {" "}
            · {w.status === "approved" ? "Approved" : "Rejected"} on {shortDate(utc(w.decided_at))}
          </>
        )}
      </p>
      {w.status === "pending" && (
        <div className="row">
          <ConfirmButton
            label="Approve"
            tone="primary"
            question={`Approve "${short(w.wording)}" for ${pointLabel(p)}?`}
            confirmLabel="Approve"
            onConfirm={() => onDecide("approve")}
          />
          <ConfirmButton
            label="Reject"
            tone="quiet"
            question={`Reject "${short(w.wording)}" for ${pointLabel(p)}?`}
            confirmLabel="Reject"
            onConfirm={() => onDecide("reject")}
          />
        </div>
      )}
    </li>
  );
}
