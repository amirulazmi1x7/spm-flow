// Sign in / Register (one screen, two modes). After signing in, each role
// goes to its own section, or back to the page that sent them here.
// Look: DESIGN.md §5.5; plan: docs/plans/redesign-signin.md.
import { useState } from "react";
import type { FormEvent } from "react";
import { Navigate, useNavigate, useSearchParams } from "react-router";
import { ApiError, HOME_BY_ROLE } from "../api/client";
import type { User } from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { FullPageMessage } from "../auth/RequireRole";

type Mode = "signin" | "register";

/** Only follow `next` to a path inside this app (no open redirect). */
function safeNext(next: string | null): string | null {
  return next && next.startsWith("/") && !next.startsWith("//") ? next : null;
}

function destination(user: User, next: string | null): string {
  if (user.role === "teacher" && !user.approved) return "/pending";
  const home = HOME_BY_ROLE[user.role];
  return next && next.startsWith(home) ? next : home;
}

export default function SignIn() {
  const { state, signIn, register } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));

  const [mode, setMode] = useState<Mode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [isTeacher, setIsTeacher] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (state.status === "loading") return <FullPageMessage>Loading…</FullPageMessage>;
  if (state.status === "signed-in") return <Navigate to={destination(state.user, next)} replace />;

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (mode === "register" && password.length < 8) {
      setError("Use a password of at least 8 characters.");
      return;
    }
    setBusy(true);
    try {
      const user =
        mode === "signin"
          ? await signIn({ email, password })
          : await register({ email, password, is_teacher: isTeacher });
      navigate(destination(user, next), { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
    } finally {
      setBusy(false);
    }
  }

  function switchMode(m: Mode) {
    setMode(m);
    setError(null);
  }

  return (
    <div className="center-page">
      <div className="signin-card">
        <img className="signin-logo" src="/brand/spm-flow-logo.svg" alt="SPM Flow" />
        <p className="signin-tagline">Your SPM study partner.</p>

        <div
          className={`signin-seg${mode === "register" ? " right" : ""}`}
          role="tablist"
          aria-label="Sign in or register"
        >
          <span className="signin-thumb" aria-hidden="true" />
          <button type="button" role="tab" aria-selected={mode === "signin"} onClick={() => switchMode("signin")}>
            Sign in
          </button>
          <button type="button" role="tab" aria-selected={mode === "register"} onClick={() => switchMode("register")}>
            Register
          </button>
        </div>

        <form className="signin-form" onSubmit={handleSubmit} noValidate>
          <label className="signin-field">
            <span>Email</span>
            <input
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <label className="signin-field">
            <span>Password</span>
            <input
              type="password"
              autoComplete={mode === "signin" ? "current-password" : "new-password"}
              required
              minLength={mode === "register" ? 8 : undefined}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {mode === "register" && (
            <label className="signin-check">
              <input type="checkbox" checked={isTeacher} onChange={(e) => setIsTeacher(e.target.checked)} />
              <span>I am a teacher (an admin approves teacher accounts)</span>
            </label>
          )}
          {error && (
            <p className="signin-error" role="alert">
              {error}
            </p>
          )}
          <button type="submit" className="btn signin-submit" disabled={busy || !email || !password}>
            {busy ? "Please wait…" : mode === "signin" ? "Sign in" : "Create account"}
          </button>
        </form>
        <p className="signin-foot">Use a made-up name and email. SPM Flow stores no real student details.</p>
      </div>
    </div>
  );
}
