import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` serves on :5173 and forwards /api to the backend, so the
// session cookie stays same-origin, exactly as behind nginx in production.
// Point it elsewhere with API_TARGET, e.g. API_TARGET=http://localhost:8080
// to use the backend inside `docker compose up`.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: process.env.API_TARGET ?? "http://localhost:8080", changeOrigin: true },
    },
  },
});
