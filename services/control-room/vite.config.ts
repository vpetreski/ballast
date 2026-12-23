import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig(({ mode }) => ({
  plugins: [react()],
  // Two builds of one page: "demo" needs no server at all, "live" also shows the running system behind it.
  define: { __LIVE__: JSON.stringify(mode === "live") },
  build: {
    // Phones are updated late. This covers the syntax; tests/browser/old-phone.ts covers what is missing in the libraries.
    target: "es2022",
    // Everything is a file of its own: the content security policy allows no data: URL and no inline script.
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
  },
  worker: { format: "es" },
}));
