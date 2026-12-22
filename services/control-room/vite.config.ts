import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  // Two builds of one page: "demo" needs no server at all, "live" also shows the running system behind it.
  define: { __LIVE__: JSON.stringify(mode === "live") },
  build: {
    target: "es2024",
    // Everything is a file of its own: the content security policy allows no data: URL and no inline script.
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
  },
  worker: { format: "es" },
}));
