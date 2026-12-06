// /student: loaded only when a student opens it.
import { Route, Routes } from "react-router";
import { AppLayout } from "../../layouts/AppLayout";
import { Placeholder } from "../Placeholder";
import Library from "./Library";
import PointDetail from "./PointDetail";
import Practice from "./Practice";
import Results from "./Results";
import SummaryPage from "./Summary";

const TABS = [
  { to: "/student", label: "Papers", end: true },
  { to: "/student/progress", label: "My progress" },
  { to: "/student/reviews", label: "My review requests" },
];

const isPractice = (pathname: string) => /^\/student\/attempts\/[^/]+$/.test(pathname);
const isPointDetail = (pathname: string) => /^\/student\/answers\/[^/]+\/points\/[^/]+$/.test(pathname);

export default function StudentSection() {
  return (
    <Routes>
      <Route element={<AppLayout tabs={TABS} wide={(p) => isPractice(p) || isPointDetail(p)} />}>
        <Route index element={<Library />} />
        <Route path="progress" element={<SummaryPage scope="all" />} />
        <Route path="reviews" element={<Placeholder title="My review requests" mockup="student-05-request.html" />} />
        <Route path="attempts/:attemptId" element={<Practice />} />
        <Route path="attempts/:attemptId/results" element={<Results />} />
        <Route path="attempts/:attemptId/summary" element={<SummaryPage scope="attempt" />} />
        <Route path="answers/:answerId/points/:verdictId" element={<PointDetail />} />
        <Route
          path="points/:verdictId/review"
          element={<Placeholder title="Request a teacher review" mockup="student-05-request.html" />}
        />
        <Route path="*" element={<Placeholder title="Page not found" mockup="index.html" note="This page doesn't exist." />} />
      </Route>
    </Routes>
  );
}
