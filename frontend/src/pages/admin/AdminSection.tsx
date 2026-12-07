// /admin: loaded only when an admin opens it. No Jobs tab: screen 16 is outside this
// submission's scope (docs/spec.md), so /admin/jobs falls through to "Page not found".
import { Route, Routes } from "react-router";
import { AppLayout } from "../../layouts/AppLayout";
import { Placeholder } from "../Placeholder";
import AcceptedWordings from "./AcceptedWordings";
import Papers from "./Papers";
import TeacherApprovals from "./TeacherApprovals";

const TABS = [
  { to: "/admin", label: "Papers", end: true },
  { to: "/admin/wordings", label: "Accepted wordings" },
  { to: "/admin/teachers", label: "Teacher approvals" },
];

export default function AdminSection() {
  return (
    <Routes>
      <Route element={<AppLayout tabs={TABS} />}>
        <Route index element={<Papers />} />
        <Route
          path="papers/:paperId/pages"
          element={
            <Placeholder
              title="Assign pages"
              mockup="admin-01-papers.html"
              note="Assign the question and scheme pages for this paper. This screen is coming next."
            />
          }
        />
        <Route path="papers/:paperId" element={<Placeholder title="Extraction check" mockup="admin-02-extraction.html" />} />
        <Route path="wordings" element={<AcceptedWordings />} />
        <Route path="teachers" element={<TeacherApprovals />} />
        <Route path="*" element={<Placeholder title="Page not found" mockup="index.html" note="This page doesn't exist." />} />
      </Route>
    </Routes>
  );
}
