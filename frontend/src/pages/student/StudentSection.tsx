// /student: loaded only when a student opens it.
import { Route, Routes } from "react-router";
import { AppLayout } from "../../layouts/AppLayout";
import { Placeholder } from "../Placeholder";
import Library from "./Library";

const TABS = [
  { to: "/student", label: "Papers", end: true },
  { to: "/student/progress", label: "My progress" },
  { to: "/student/reviews", label: "My review requests" },
];

export default function StudentSection() {
  return (
    <Routes>
      <Route element={<AppLayout tabs={TABS} />}>
        <Route index element={<Library />} />
        <Route path="progress" element={<Placeholder title="My progress" mockup="student-06-summary.html" />} />
        <Route path="reviews" element={<Placeholder title="My review requests" mockup="student-05-request.html" />} />
        <Route
          path="attempts/:attemptId"
          element={<Placeholder title="Practice" mockup="student-02-practice.html" />}
        />
        <Route path="*" element={<Placeholder title="Page not found" mockup="index.html" note="This page doesn't exist." />} />
      </Route>
    </Routes>
  );
}
