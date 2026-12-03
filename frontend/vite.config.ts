import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Local runs point the proxy at the API port; Compose serves the UI through nginx instead.
const target = process.env.P16_API_URL || "http://127.0.0.1:8000";
const proxyRoutes = Object.fromEntries(
  ["/api", "/health", "/openapi.json", "/docs", "/metrics", "/redoc"].map((path) => [path, target]),
);

export default defineConfig({
  plugins: [react()],
  server: { proxy: proxyRoutes },
  preview: { proxy: proxyRoutes },
});
