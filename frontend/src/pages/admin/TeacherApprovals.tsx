// Teacher approvals (spec: docs/plans/admin-wordings-teachers.md, screen 15): teachers who registered
// wait here until an admin approves them; approved teachers are listed below, read-only.
// Route: /admin/teachers
import { useEffect, useRef, useState } from "react";
import { ApiError, api, unwrap } from "../../api/client";
import type { Schemas } from "../../api/client";
import { FullPageMessage } from "../../auth/RequireRole";
import { shortDateTime, utc } from "../../components/time";
import { ConfirmButton } from "./ConfirmButton";

type User = Schemas["AdminUserOut"];

function errorText(err: unknown, fallback: string): string {
  return err instanceof ApiError ? err.message : fallback;
}

export default function TeacherApprovals() {
  const [load, setLoad] = useState<{ status: "loading" } | { status: "error"; message: string } | { status: "ok"; users: User[] }>({
    status: "loading",
  });
  const [reload, setReload] = useState(0);
  const [alert, setAlert] = useState("");
  const [notice, setNotice] = useState("");
  const statusLine = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    let cancelled = false;
    // A re-fetch keeps the list on screen until the new one arrives.
    unwrap(api.GET("/api/admin/users", { params: { query: { role: "teacher" } } }))
      .then((users) => !cancelled && setLoad({ status: "ok", users }))
      .catch(
        (err) =>
          !cancelled &&
          setLoad((l) => (l.status === "ok" ? l : { status: "error", message: errorText(err, "Couldn't load the teacher accounts.") })),
      );
    return () => {
      cancelled = true;
    };
  }, [reload]);

  async function approve(u: User): Promise<boolean> {
    setAlert("");
    setNotice("");
    try {
      const updated = await unwrap(api.POST("/api/admin/users/{user_id}/approve", { params: { path: { user_id: u.id } } }));
      setLoad((l) => (l.status === "ok" ? { ...l, users: l.users.map((x) => (x.id === updated.id ? updated : x)) } : l));
      setNotice(`Approved ${updated.email}.`);
      setTimeout(() => statusLine.current?.focus(), 0);
      return true;
    } catch (err) {
      setAlert(errorText(err, "Couldn't approve this account."));
      if (err instanceof ApiError && (err.status === 404 || err.status === 409)) setReload((n) => n + 1);
      return false;
    }
  }

  if (load.status === "loading") return <FullPageMessage>Loading teacher accounts…</FullPageMessage>;
  if (load.status === "error") {
    return (
      <div className="card empty">
        <p role="alert">{load.message}</p>
      </div>
    );
  }

  const waiting = load.users.filter((u) => !u.approved);
  const approved = load.users.filter((u) => u.approved);

  return (
    <div className="admin-page staff-read">
      <h1>Teacher approvals</h1>
      <p className="sub">Teachers who register wait here until you approve them. They get in on their next page load after approval.</p>

      <p className="flag" role="alert">
        {alert}
      </p>
      <p ref={statusLine} className="small" role="status" tabIndex={-1}>
        {notice}
      </p>

      <section aria-labelledby="waiting-teachers">
        <h2 id="waiting-teachers">Waiting for approval</h2>
        {waiting.length === 0 ? (
          <div className="card empty">
            <p>No teachers are waiting.</p>
          </div>
        ) : (
          <TeacherTable users={waiting} caption="Teachers waiting for approval" onApprove={approve} />
        )}
      </section>

      <section aria-labelledby="approved-teachers">
        <h2 id="approved-teachers">Approved teachers</h2>
        {approved.length === 0 ? (
          <div className="card empty">
            <p>No approved teachers yet.</p>
          </div>
        ) : (
          <TeacherTable users={approved} caption="Approved teachers" />
        )}
      </section>
    </div>
  );
}

function TeacherTable({ users, caption, onApprove }: { users: User[]; caption: string; onApprove?: (u: User) => Promise<boolean> }) {
  return (
    <div className="card table-scroll">
      <table className="list admin-table">
        <caption className="visually-hidden">{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Email</th>
            <th scope="col">Registered</th>
            {onApprove && (
              <th scope="col">
                <span className="visually-hidden">Action</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {users.map((u) => (
            <tr key={u.id}>
              <td>{u.email}</td>
              <td className="small nowrap">{shortDateTime(utc(u.created_at))}</td>
              {onApprove && (
                <td>
                  <ConfirmButton
                    label="Approve"
                    tone="primary"
                    question={`Approve ${u.email} as a teacher? They will see the answers attached to review requests.`}
                    confirmLabel="Approve"
                    onConfirm={() => onApprove(u)}
                  />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
