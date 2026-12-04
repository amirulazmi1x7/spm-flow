// Stand-in for a screen that isn't built yet, so every route in the schedule
// is reachable from day one. Delete each use as its real screen lands.
export function Placeholder({ title, mockup, note }: { title: string; mockup: string; note?: string }) {
  return (
    <>
      <h1>{title}</h1>
      <p className="sub">{note ?? "This screen is coming soon."}</p>
      <div className="card empty">
        Design: <code>docs/mockups/html/{mockup}</code>
      </div>
    </>
  );
}
