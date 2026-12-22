import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "tests",
  timeout: 60_000,
  expect: { timeout: 30_000 }, // the service may still be reading its topics
  workers: 2,
  forbidOnly: true,
  reporter: "list",
  use: { ...devices["Desktop Chrome"], baseURL: process.env.MEMBERS_URL, trace: "off" },
});
