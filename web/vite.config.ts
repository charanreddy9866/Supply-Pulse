import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, everything is proxied to the single-process backend on :8000
// (uvicorn supplypulse.apps:dev_app). Override with VITE_BACKEND.
const backend = process.env.VITE_BACKEND ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": backend,
      "/ingest": backend,
      "/health": backend,
      "/ws": { target: backend.replace(/^http/, "ws"), ws: true },
    },
  },
});
