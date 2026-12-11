import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  base: process.env.GITHUB_PAGES === "true" ? "/nexus-agents/" : "/",
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8090",
      "/healthz": "http://localhost:8090",
      "/readyz": "http://localhost:8090",
      "/metrics": "http://localhost:8090"
    }
  }
});
