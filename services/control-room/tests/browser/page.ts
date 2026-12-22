import { AxeBuilder } from "@axe-core/playwright";
import { test as base, expect, type Page } from "@playwright/test";
import { type Mock, serve } from "./server.ts";

export { expect };

/** Every test gets its own server, and fails if the page wrote an error: a refused script or style shows up there. */
export const test = base.extend<{ demo: Mock; live: Mock; complaints: string[] }>({
  // biome-ignore lint/correctness/noEmptyPattern: Playwright reads the names of the fixtures from this pattern
  demo: async ({}, use) => {
    await using mock = await serve("demo");
    await use(mock);
  },
  // biome-ignore lint/correctness/noEmptyPattern: as above
  live: async ({}, use) => {
    await using mock = await serve("live");
    await use(mock);
  },
  complaints: [
    async ({ page }, use) => {
      const complaints: string[] = [];
      page.on("pageerror", (error) => complaints.push(error.message));
      page.on("console", (message) => {
        // A browser reports every 4xx and 5xx here. Those are the business of the tests that cause them.
        if (message.type() === "error" && !message.text().includes("Failed to load resource"))
          complaints.push(message.text());
      });
      await use(complaints);
      expect(complaints).toEqual([]);
    },
    { auto: true },
  ],
});

export const moveTo = (page: Page, label: string | RegExp, value: number) =>
  page.getByRole("slider", { name: label }).fill(String(value));

export const island = (page: Page, name: "A" | "B" | "C") => page.locator(`article[data-case=${name}]`);

export async function seriousFindings(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  return violations
    .filter(({ impact }) => impact === "serious" || impact === "critical")
    .map(({ id, nodes }) => ({ id, where: nodes.map((n) => n.target.join(" ")) }));
}

export const overflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
