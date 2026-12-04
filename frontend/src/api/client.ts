// Typed API client. Every path, body and response type comes from
// src/api/schema.d.ts, which is generated from backend/openapi.json:
//   npm run gen:api
// Re-run it whenever the backend contract changes; tsc then flags any screen
// that no longer matches.
import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type User = Schemas["UserOut"];
export type Role = User["role"];

// Same origin: nginx (production) and Vite's dev proxy both forward /api to
// the backend, so the httpOnly session cookie is sent automatically.
export const api = createClient<paths>({ baseUrl: "/", credentials: "same-origin" });

/** An error response from the backend: `{"error": {"code", "message"}}`. */
export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function toApiError(status: number, body: unknown): ApiError {
  const detail = (body as { error?: { code?: unknown; message?: unknown } } | undefined)?.error;
  if (detail && typeof detail.code === "string" && typeof detail.message === "string") {
    return new ApiError(status, detail.code, detail.message);
  }
  if (status === 422) {
    return new ApiError(status, "invalid_request", "Please check the form and try again.");
  }
  return new ApiError(status, "unexpected", "Something went wrong. Please try again.");
}

/**
 * Unwraps an openapi-fetch result: returns the data, or throws an ApiError
 * with the backend's own message (safe to show on screen).
 *
 *   const papers = await unwrap(api.GET("/api/papers"));
 */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result: { data?: T; error?: unknown; response: Response };
  try {
    result = await call;
  } catch {
    throw new ApiError(0, "network", "Can't reach SPM Flow. Check your connection and try again.");
  }
  const { data, error, response } = result;
  if (!response.ok || error !== undefined) throw toApiError(response.status, error);
  return data as T;
}

/** Where each role lands after signing in. */
export const HOME_BY_ROLE: Record<Role, string> = {
  student: "/student",
  teacher: "/teacher",
  admin: "/admin",
};
