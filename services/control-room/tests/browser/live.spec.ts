import { expect, landOutsideItsMap, overflow, seriousFindings, test } from "./page.ts";
import { EVENT } from "./server.ts";

const step = (name: string) => `[data-step=${name}]`;

test("one event can be followed from the order to the explanation", async ({ page, live }) => {
  await page.goto(live.url);
  await expect(page.locator(step("order"))).toContainText("40 MW");
  await expect(page.locator(step("order"))).toContainText("12 ISL per MW and hour");
  await expect(page.locator(step("event"))).toContainText(EVENT);
  await expect(page.locator(step("event"))).toContainText("49.195 Hz");
  await expect(page.locator(step("evidence"))).toContainText("10,000");
  await expect(page.locator(step("verdict"))).toContainText("9,999 homes");
  await expect(page.locator(step("verdict"))).toContainText(/disputed\s*1 home/i);
  await expect(page.locator(step("payment"))).toContainText("0.177961 ISL");
  await expect(page.locator(step("explanation"))).toContainText("The frequency fell to 49.195 Hz");
  await expect(page.locator("[data-step][data-state=done]")).toHaveCount(6);
  for (const name of ["market", "dispatch", "edge", "gateway", "pulse", "ledger", "members", "copilot"]) {
    await expect(page.getByRole("link", { name, exact: true }).first()).toHaveAttribute(
      "href",
      `https://github.com/vpetreski/ballast/tree/main/services/${name}`,
    );
  }
});

test("a missing service leaves one calm panel, and comes back by itself", async ({ page, live }) => {
  live.away.add("market").add("copilot");
  await page.goto(live.url);
  await expect(page.locator("[data-service=market]")).toContainText("is not available");
  await expect(page.locator("[data-service=copilot]")).toContainText("is not available");
  await expect(page.locator(step("verdict"))).toContainText("9,999 homes");
  await expect(page.locator("article[data-case=B]")).toBeVisible();
  live.away.clear();
  await expect(page.locator("[data-service=market]")).toContainText("40 MW");
  await expect(page.locator("[data-service=copilot]")).toContainText("49.195 Hz");
});

test("with every service missing the page still works", async ({ page, live }) => {
  const all = ["edge", "pulse", "dispatch", "market", "ledger", "members", "copilot"];
  for (const name of all) live.away.add(name);
  await page.goto(live.url);
  // Service by service: a count would also be right for a moment while the answers are still coming in.
  for (const name of all)
    await expect(page.locator(`[data-service=${name}][data-trouble=away]`).first()).toBeVisible();
  await expect(page.locator(".verdict")).toContainText("as many as with no homes at all");
  expect(await seriousFindings(page)).toEqual([]);
});

test("a service that stops answering keeps its last words, and says so", async ({ page, live }) => {
  await page.goto(live.url);
  await expect(page.locator("[data-service=ledger]")).toContainText("40,004");
  live.away.add("ledger");
  await expect(page.locator("[data-service=ledger]")).toContainText("has stopped answering");
  await expect(page.locator("[data-service=ledger]")).toContainText("40,004");
});

test("an answer in an unknown form stays inside its panel", async ({ page, live }) => {
  live.answers["ledger/v1/books"] = { postings: "many" };
  await page.goto(live.url);
  await expect(page.locator("[data-service=ledger]")).toContainText("does not understand");
  await expect(page.locator("[data-service=members]")).toContainText("0.177961 ISL");
});

test("an interrupted stream says so, resumes, and leaves a hole in the line", async ({ page, live }) => {
  await page.goto(live.url);
  await expect.poll(() => live.streams()).toBe(1);
  live.push(100_000_000, 50);
  live.push(101_000_000, 49.6);
  await expect(page.locator("[data-link=live]")).toBeVisible();
  await expect(page.locator(".state")).toContainText("49.60 Hz");

  // First broken off, then refused, as when pulse restarts.
  live.away.add("pulse");
  live.cut();
  await expect(page.locator("[data-link=interrupted]")).toBeVisible();
  await page.waitForTimeout(1_500);
  live.away.delete("pulse");
  await expect.poll(() => live.streams(), { timeout: 20_000 }).toBe(1);
  live.push(110_000_000, 49.9);
  live.push(111_000_000, 49.95);
  await expect(page.locator("[data-link=live]")).toBeVisible();
  await expect(page.locator(".state")).toContainText("49.95 Hz");
  expect((await page.locator("path.now").getAttribute("d"))?.match(/M/g)).toHaveLength(2);
});

test("the lights of the live island follow edge", async ({ page, live }) => {
  live.answers["edge/v1/state"] = {
    ...(live.answers["edge/v1/state"] as object),
    customers_cut_w: 80_000_000,
    scenario_us: 110_000_000,
  };
  await page.goto(live.url);
  await expect(page.locator(".state")).toContainText("2,000 of 10,000");
  await expect(page.locator(".trip-form")).toContainText("A run is going on. It ends in 140 s");
  await expect(page.getByRole("button", { name: "Trip the unit" })).toBeDisabled();
});

test("the visitor can make the unit fail, and hears when edge refuses", async ({ page, live }) => {
  await page.goto(live.url);
  await page.getByRole("radio", { name: /^C / }).check();
  await page.getByRole("button", { name: "Trip the unit" }).click();
  await expect.poll(() => live.posts).toEqual([{ path: "edge/v1/trips", body: { case: "C", speed: 1 } }]);
  live.reply = { status: 409, body: { error: "a trip is already running" } };
  await page.getByRole("button", { name: "Trip the unit" }).click();
  await expect(page.locator(".trip-form")).toContainText("a trip is already running");
});

test("a person approves or rejects, and only a signed-in one", async ({ page, live }) => {
  await page.goto(live.url);
  live.reply = { status: 401, body: {} };
  await page.getByLabel("Reason").fill("Seen and agreed");
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.locator(".decide [role=status]")).toContainText("Only a signed-in operator");
  await page.getByLabel("Operator's password").fill("wrong");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator(".decide [role=alert]")).toContainText("not the password");
  expect(await seriousFindings(page)).toEqual([]);
  live.reply = { status: 200, body: {} };
  await page.getByLabel("Operator's password").fill("right");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByLabel("Operator's password")).toHaveCount(0);
  await expect(page.locator(".decide [role=status]")).toContainText("You are signed in");
  await page.getByRole("button", { name: "Reject" }).click();
  await expect(page.locator(".decide [role=status]")).toContainText("Rejected.");
  expect(live.posts).toEqual([
    {
      path: "copilot/v1/proposals/proposal-1/decision",
      body: { outcome: "APPROVED", reason: "Seen and agreed" },
    },
    { path: "copilot/v1/session", body: { password: "wrong" } },
    { path: "copilot/v1/session", body: { password: "right" } },
    {
      path: "copilot/v1/proposals/proposal-1/decision",
      body: { outcome: "REJECTED", reason: "Seen and agreed" },
    },
  ]);
});

for (const width of [390, 1440, 2560]) {
  test(`live at ${width} px: nothing serious from axe, nothing wider than the screen`, async ({
    page,
    live,
  }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto(live.url);
    await expect(page.locator("[data-step][data-state=done]")).toHaveCount(6);
    expect(await seriousFindings(page)).toEqual([]);
    expect(await overflow(page)).toBe(0);
    expect(await landOutsideItsMap(page)).toEqual([]);
  });
}
