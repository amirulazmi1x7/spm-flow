// Routes. Each role's section is a separate chunk, loaded only when opened,
// and guarded by <RequireRole> on entry. The backend still checks the role on
// every request; hiding screens here is only for a sensible UI.
import { Suspense, lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import { HOME_BY_ROLE } from "./api/client";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { FullPageMessage, RequireRole } from "./auth/RequireRole";
import { Backdrop } from "./components/Backdrop";
import NotFound from "./pages/NotFound";
import Pending from "./pages/Pending";
import SignIn from "./pages/SignIn";

const StudentSection = lazy(() => import("./pages/student/StudentSection"));
const TeacherSection = lazy(() => import("./pages/teacher/TeacherSection"));
const AdminSection = lazy(() => import("./pages/admin/AdminSection"));

/** "/" sends each user to their own section. */
function Home() {
  const { state } = useAuth();
  if (state.status === "loading") return <FullPageMessage>Loading…</FullPageMessage>;
  if (state.status === "signed-out") return <Navigate to="/signin" replace />;
  const { user } = state;
  if (user.role === "teacher" && !user.approved) return <Navigate to="/pending" replace />;
  return <Navigate to={HOME_BY_ROLE[user.role]} replace />;
}

export default function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <Backdrop />
        <div className="app-layer">
          <Suspense fallback={<FullPageMessage>Loading…</FullPageMessage>}>
            <Routes>
              <Route path="/" element={<Home />} />
              <Route path="/signin" element={<SignIn />} />
              <Route path="/pending" element={<Pending />} />
              <Route
                path="/student/*"
                element={
                  <RequireRole role="student">
                    <StudentSection />
                  </RequireRole>
                }
              />
              <Route
                path="/teacher/*"
                element={
                  <RequireRole role="teacher">
                    <TeacherSection />
                  </RequireRole>
                }
              />
              <Route
                path="/admin/*"
                element={
                  <RequireRole role="admin">
                    <AdminSection />
                  </RequireRole>
                }
              />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </Suspense>
        </div>
      </BrowserRouter>
    </AuthProvider>
  );
}
