// /teacher: loaded only when a teacher opens it.
import { Route, Routes } from "react-router";
import { AppLayout } from "../../layouts/AppLayout";
import { Placeholder } from "../Placeholder";

const TABS = [{ to: "/teacher", label: "Review queue", end: true }];

export default function TeacherSection() {
  return (
    <Routes>
      <Route element={<AppLayout tabs={TABS} />}>
        <Route index element={<Placeholder title="Review queue" mockup="teacher-01-queue.html" />} />
        <Route path="reviews/:reviewId" element={<Placeholder title="Review" mockup="teacher-02-review.html" />} />
        <Route path="*" element={<Placeholder title="Page not found" mockup="index.html" note="This page doesn't exist." />} />
      </Route>
    </Routes>
  );
}
