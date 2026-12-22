import { AxeBuilder } from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const homes = {
  delivered: "Your battery earned 0.180225 ISL",
  short: "Your battery earned",
  absent: "Your battery earned",
  disputed: "Your battery earned",
  corrected: "Your battery earned",
  unfinished: "Your battery earned",
};
const widths = { phone: { width: 390, height: 844 }, desk: { width: 1440, height: 900 } };

/** Every column a person could add up, with the total printed under it, in millionths. */
const columns = (page: Page) =>
  page.locator("table").evaluateAll((tables) =>
    tables.map((table) => {
      const read = (cell: Element) => Math.round(Number((cell.textContent ?? "").replace("−", "-").replaceAll(",", "")) * 1e6);
      return {
        sum: [...table.querySelectorAll("tbody td")].map(read).reduce((a, b) => a + b, 0),
        total: read(table.querySelector("tfoot td") as Element),
      };
    }),
  );

test.beforeAll(async ({ request }) => {
  await expect.poll(async () => (await request.get("/healthz")).status()).toBe(200);
});

for (const [name, viewport] of Object.entries(widths))
  for (const [home, headline] of Object.entries(homes))
    test(`${home} at ${name} width: reads well, adds up, asks nobody else`, async ({ page, baseURL }) => {
      const complaints: string[] = [];
      const strangers: string[] = [];
      page.on("console", (message) => complaints.push(message.text()));
      page.on("request", (request) => request.url().startsWith(`${baseURL}/`) || strangers.push(request.url()));

      await page.setViewportSize(viewport);
      await page.goto(`/statements/${home}`);
      await expect(page.getByRole("heading", { level: 1 })).toContainText(headline);

      expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
      for (const { sum, total } of await columns(page)) expect(sum).toBe(total);
      expect(await page.evaluate(() => document.fonts.check("16px B612"))).toBe(true);
      expect({ complaints, strangers }).toEqual({ complaints: [], strangers: [] });
      if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/members-${viewport.width}-${home}.png`, fullPage: true });
    });

test("the page is whole without scripts, and carries none", async ({ browser, baseURL }) => {
  const page = await (await browser.newContext({ javaScriptEnabled: false, baseURL })).newPage();
  const answer = await page.goto("/statements/delivered");
  await expect(page.getByText("It was back after 1 min 21 s.").first()).toBeVisible();
  expect(await answer?.text()).not.toMatch(/<script|style=| on\w+=/);
  expect(answer?.headers()["content-security-policy"]).toContain("default-src 'none'");
});

test("a printed statement is dark on white and fits A4", async ({ page }) => {
  await page.goto("/statements/corrected");
  await page.emulateMedia({ media: "print" });
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).backgroundColor)).toBe("rgb(255, 255, 255)");
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).color)).toBe("rgb(0, 0, 0)");
  // The width of A4 without its margins, at 96 dots to the inch.
  await page.setViewportSize({ width: 657, height: 1000 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  const pdf = await page.pdf({ preferCSSPageSize: true, path: process.env.SHOTS && `${process.env.SHOTS}/members-print.pdf` });
  expect(pdf.toString("latin1").match(/\/Type\s*\/Page\b/g)?.length).toBeLessThanOrEqual(3);
});

test("nothing yet, nonsense and other methods are answered plainly", async ({ page, request }) => {
  expect((await page.goto("/statements/nobody"))?.status()).toBe(404);
  await expect(page.getByRole("heading")).toHaveText("There is no statement for nobody yet");
  for (const path of ["/v1/statements/nobody", "/v1/statements/%3Cb%3E", "/statements/a'b", "/assets/..%2F..%2FGemfile", "/"])
    expect((await request.get(path)).status(), path).toBe(404);
  expect((await request.post("/v1/statements/delivered")).status()).toBe(405);
  expect((await request.head("/statements/delivered")).status()).toBe(200);
});
