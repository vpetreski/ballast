import { defineConfig } from "vitest/config";

export default defineConfig({
  // The map test keeps many cores busy, so the others get more time than they need alone.
  test: { include: ["tests/unit/**/*.test.ts"], testTimeout: 60_000 },
});
