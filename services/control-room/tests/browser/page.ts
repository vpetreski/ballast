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

/** The map is computed in 2,806 runs, and how long that takes is up to the machine. So this waits for the page to say it is done. */
export const mapIsExact = (page: Page) =>
  expect(page.locator(".paper")).toHaveAttribute("data-exact", "true", { timeout: 60_000 });

export async function seriousFindings(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  return violations
    .filter(({ impact }) => impact === "serious" || impact === "critical")
    .map(({ id, nodes }) => ({ id, where: nodes.map((n) => n.target.join(" ")) }));
}

/** The lights are fitted into the box of their map. Land that is larger than this box is not under its lights. */
export const landOutsideItsMap = (page: Page) =>
  page.locator(".land").evaluateAll((all) =>
    all
      .map((land) => {
        const [drawn, box] = [land.getBoundingClientRect(), land.parentElement?.getBoundingClientRect()];
        return box ? Math.round(Math.max(drawn.width - box.width, drawn.height - box.height)) : Number.NaN;
      })
      .filter((extra) => !(extra <= 1)),
  );

/** What is drawn past the edge of the screen does not make the page wider: it is only cut off. */
export const namesCutOff = (page: Page) =>
  page
    .locator(".head text")
    .evaluateAll((all) =>
      all.filter((e) => e.getBoundingClientRect().right > innerWidth).map((e) => e.textContent),
    );

export const overflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
