// Who is signed in. Asks GET /api/auth/me once on load (the session cookie is
// httpOnly, so the page can't read it), then keeps the user in memory.
// The backend checks the role on every request; this only decides which
// screens to show.
import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { ApiError, api, unwrap } from "../api/client";
import type { Schemas, User } from "../api/client";

type AuthState =
  | { status: "loading" }
  | { status: "signed-out" }
  | { status: "signed-in"; user: User };

interface AuthApi {
  state: AuthState;
  signIn: (body: Schemas["LoginRequest"]) => Promise<User>;
  register: (body: Schemas["RegisterRequest"]) => Promise<User>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthApi | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading" });

  useEffect(() => {
    let cancelled = false;
    unwrap(api.GET("/api/auth/me"))
      .then((user) => !cancelled && setState({ status: "signed-in", user }))
      .catch((err: unknown) => {
        if (cancelled) return;
        // 401 just means "no session yet". Anything else (backend down) also
        // lands on sign-in, where the next request shows the real error.
        if (!(err instanceof ApiError && err.status === 401)) console.warn("auth/me failed", err);
        setState({ status: "signed-out" });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const signIn = useCallback(async (body: Schemas["LoginRequest"]) => {
    const user = await unwrap(api.POST("/api/auth/login", { body }));
    setState({ status: "signed-in", user });
    return user;
  }, []);

  const register = useCallback(async (body: Schemas["RegisterRequest"]) => {
    const user = await unwrap(api.POST("/api/auth/register", { body }));
    setState({ status: "signed-in", user });
    return user;
  }, []);

  const signOut = useCallback(async () => {
    try {
      await unwrap(api.POST("/api/auth/logout"));
    } finally {
      setState({ status: "signed-out" });
    }
  }, []);

  const value = useMemo(() => ({ state, signIn, register, signOut }), [state, signIn, register, signOut]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthApi {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside <AuthProvider>");
  return ctx;
}

/** The signed-in user. Only for components rendered inside <RequireRole>. */
export function useUser(): User {
  const { state } = useAuth();
  if (state.status !== "signed-in") throw new Error("useUser called while signed out");
  return state.user;
}
