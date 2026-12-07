// /teacher: loaded only when a teacher opens it.
import { Route, Routes } from "react-router";
import { AppLayout } from "../../layouts/AppLayout";
import { Placeholder } from "../Placeholder";
import ReviewPointRoute from "./ReviewPoint";
import ReviewQueue from "./ReviewQueue";

const TABS = [{ to: "/teacher", label: "Review queue", end: true }];

export default function TeacherSection() {
  return (
    <Routes>
      <Route element={<AppLayout tabs={TABS} />}>
        <Route index element={<ReviewQueue />} />
        <Route path="reviews/:reviewId" element={<ReviewPointRoute />} />
        <Route path="*" element={<Placeholder title="Page not found" mockup="index.html" note="This page doesn't exist." />} />
      </Route>
    </Routes>
  );
}
