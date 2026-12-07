# SPM Flow frontend

React 18 + TypeScript, built with Vite, routed with React Router 7. Owner: Amirul.

## Run it

Whole app (what the VM runs), from the repository root:

```bash
docker compose up --build
```

Open http://localhost:8080. Sign-in is real: the demo accounts
(`student@demo.test`, `teacher@demo.test`, `pending.teacher@demo.test`,
`admin@demo.test`) use the `DEMO_PASSWORD` from your `.env`. It is set when the
accounts are first created, so set it before the first start (or start with a
fresh database volume).

Fast reload while working on screens (needs the stack above running for the API):

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Vite forwards `/api` to `http://localhost:8080`
(change it with `API_TARGET=...`).

## API types

`src/api/schema.d.ts` is generated from `backend/openapi.json`. After the
backend contract changes:

```bash
npm run gen:api
npm run typecheck
```

Call the API through `api` and `unwrap` in `src/api/client.ts`:

```ts
const papers = await unwrap(api.GET("/api/papers"));
```

`unwrap` throws an `ApiError` whose `message` is the backend's own text, safe
to show on screen.

## Layout

| Path | What |
|---|---|
| `src/App.tsx` | Routes; `/student`, `/teacher`, `/admin` each load lazily behind `RequireRole` |
| `src/auth/` | Who is signed in (`/api/auth/me`), the role check on entry |
| `src/layouts/AppLayout.tsx` | Header, section tabs, sign out |
| `src/pages/<role>/` | Each section's screens (student: `Library`, `Practice`, `Results`, `PointDetail` (with the review request form), `ReviewRequests`, `Summary`; teacher: `ReviewQueue`, `ReviewPoint`; admin: `Papers` (with the upload form), `AssignPages`, `ExtractionCheck`, `AcceptedWordings`, `TeacherApprovals`) |
| `src/components/` | Pieces shared across sections: `AnswerHighlight` (quotes in an answer), `passageBody`, UTC date helpers, review status pills |
| `src/styles.css` | Base copied from `docs/mockups/html/style.css`, so screens match the mock-ups |

The frontend only hides screens; the backend checks the role on every request.

## Checks

CI runs `npx tsc --noEmit` in this folder. Run `npm run build` before pushing.
