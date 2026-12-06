// /student: loaded only when a student opens it.
import { Route, Routes } from "react-router";
import { AppLayout } from "../../layouts/AppLayout";
import { Placeholder } from "../Placeholder";
import Library from "./Library";
import Practice from "./Practice";

const TABS = [
  { to: "/student", label: "Papers", end: true },
  { to: "/student/progress", label: "My progress" },
  { to: "/student/reviews", label: "My review requests" },
];

const isPractice = (pathname: string) => /^\/student\/attempts\/[^/]+$/.test(pathname);

export default function StudentSection() {
  return (
    <Routes>
      <Route element={<AppLayout tabs={TABS} wide={isPractice} />}>
        <Route index element={<Library />} />
        <Route path="progress" element={<Placeholder title="My progress" mockup="student-06-summary.html" />} />
        <Route path="reviews" element={<Placeholder title="My review requests" mockup="student-05-request.html" />} />
        <Route path="attempts/:attemptId" element={<Practice />} />
        <Route path="answers/:answerId" element={<Placeholder title="Results" mockup="student-03-results.html" />} />
        <Route path="*" element={<Placeholder title="Page not found" mockup="index.html" note="This page doesn't exist." />} />
      </Route>
    </Routes>
  );
}
