// /admin: loaded only when an admin opens it.
import { Route, Routes } from "react-router";
import { AppLayout } from "../../layouts/AppLayout";
import { Placeholder } from "../Placeholder";
import AcceptedWordings from "./AcceptedWordings";
import TeacherApprovals from "./TeacherApprovals";

const TABS = [
  { to: "/admin", label: "Papers", end: true },
  { to: "/admin/wordings", label: "Accepted wordings" },
  { to: "/admin/teachers", label: "Teacher approvals" },
  { to: "/admin/jobs", label: "Jobs" },
];

export default function AdminSection() {
  return (
    <Routes>
      <Route element={<AppLayout tabs={TABS} />}>
        <Route index element={<Placeholder title="Papers" mockup="admin-01-papers.html" />} />
        <Route path="papers/:paperId" element={<Placeholder title="Extraction check" mockup="admin-02-extraction.html" />} />
        <Route path="wordings" element={<AcceptedWordings />} />
        <Route path="teachers" element={<TeacherApprovals />} />
        <Route path="jobs" element={<Placeholder title="Jobs and failures" mockup="index.html" />} />
        <Route path="*" element={<Placeholder title="Page not found" mockup="index.html" note="This page doesn't exist." />} />
      </Route>
    </Routes>
  );
}
