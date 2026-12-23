import { expect, landOutsideItsMap, overflow, seriousFindings, test } from "./page.ts";
import { award, EARLIER, EVENT } from "./server.ts";

const step = (name: string) => `[data-step=${name}]`;

test("one event can be followed from the order to the explanation", async ({ page, live }) => {
  await page.goto(live.url);
  await expect(page.locator(step("order"))).toContainText("40 MW");
  await expect(page.locator(step("order"))).toContainText("12 ISL per MW and hour");
  await expect(page.locator(step("event"))).toContainText(EVENT);
  await expect(page.locator(step("event"))).toContainText("49.195 Hz");
  await expect(page.locator(step("evidence"))).toContainText("10,000 of 10,000 homes");
  await expect(page.locator(step("verdict"))).toContainText("9,999 homes");
  await expect(page.locator(step("verdict"))).toContainText(/disputed\s*1 home/i);
  await expect(page.locator(step("payment"))).toContainText(/for this event\s*57\.350000 ISL/);
  await expect(page.locator(".statement")).toContainText(/For this event\s*0\.005161 ISL/);
  await expect(page.locator(".statement")).toContainText(
    /standing ready in the whole period\s*0\.172800 ISL/,
  );
  await expect(page.locator(step("explanation"))).toContainText("The frequency fell to 49.195 Hz");
  await expect(page.locator("[data-step][data-state=done]")).toHaveCount(6);
  for (const name of ["market", "dispatch", "edge", "gateway", "pulse", "ledger", "members", "copilot"]) {
    await expect(page.getByRole("link", { name, exact: true }).first()).toHaveAttribute(
      "href",
      `https://github.com/vpetreski/ballast/tree/main/services/${name}`,
    );
  }
});

test("an earlier event brings its own order, evidence, payment and explanation", async ({ page, live }) => {
  await page.goto(live.url);
  await page.getByLabel("Event", { exact: true }).selectOption(EARLIER);
  await expect(page.locator(step("order"))).toContainText("36 MW");
  await expect(page.locator(step("order"))).toContainText("10 ISL per MW and hour");
  await expect(page.locator(step("order"))).toContainText("the period is over");
  await expect(page.locator(step("event"))).toContainText("49.301 Hz");
  await expect(page.locator(step("evidence"))).toContainText("9,990 of 10,000 homes");
  await expect(page.locator(step("verdict"))).toContainText(/absent\s*10 homes/i);
  await expect(page.locator(step("payment"))).toContainText(/for this event\s*40\.959000 ISL/);
  await expect(page.locator(".statement")).toContainText(/For this event\s*0\.003690 ISL/);
  await expect(page.locator(".statement")).toContainText(
    /standing ready in the whole period\s*0\.129600 ISL/,
  );
  await expect(page.locator(".statement")).not.toContainText("0.005735");
  await expect(page.locator(step("explanation"))).toContainText("49.301 Hz");
  await expect(page.locator("[data-step][data-state=done]")).toHaveCount(6);
});

test("an event that is not judged yet keeps its own order, and nobody is paid for it", async ({
  page,
  live,
}) => {
  // The last hour of a period: the next one is already sold, and the event before is paid.
  live.answers["market/v1/awards"] = [
    award(3, 22_000_000, 7),
    ...(live.answers["market/v1/awards"] as object[]),
  ];
  live.answers[`dispatch/v1/events/${EVENT}/deliveries`] = {
    event_id: EVENT,
    settled: false,
    deliveries: [],
  };
  live.answers["copilot/v1/proposals"] = (live.answers["copilot/v1/proposals"] as object[]).slice(1);
  const operator = live.answers["ledger/v1/accounts/operator"] as { newest_entries: object[] };
  const isOther = (line: object) => !("event_id" in line && line.event_id === EVENT);
  const operatorBefore = { ...operator, newest_entries: operator.newest_entries.filter(isOther) };
  const home = live.answers["members/v1/statements/home-00001"] as { lines: object[] };
  live.answers["ledger/v1/accounts/operator"] = operatorBefore;
  live.answers["members/v1/statements/home-00001"] = { ...home, lines: home.lines.filter(isOther) };
  await page.goto(live.url);
  await expect(page.locator(step("order"))).toContainText("40 MW");
  await expect(page.locator(step("payment"))).toContainText(/for this event\s*nothing yet/);
  await expect(page.locator(step("payment"))).toContainText("Nothing is paid to home-00001 for this event");
  await expect(page.locator(step("explanation"))).toContainText("No explanation of this event yet");
  const lit = page.locator("[data-step][data-state=done]");
  await expect(lit).toHaveCount(2);
  live.answers["ledger/v1/accounts/operator"] = operator;
  await expect(page.locator(step("payment"))).toHaveAttribute("data-state", "done");
});

test("before the first event, the order is the one of the present period", async ({ page, live }) => {
  live.answers["pulse/v1/events"] = [];
  live.answers["copilot/v1/proposals"] = [];
  live.answers["market/v1/awards"] = [
    ...(live.answers["market/v1/awards"] as object[]),
    award(3, 22_000_000, 7),
  ];
  await page.goto(live.url);
  await expect(page.locator(step("order"))).toContainText("40 MW");
  await expect(page.locator(step("evidence"))).toContainText("Nothing to ask the dispatch service yet");
});

test("without pulse, the page follows the newest event that the copilot explained", async ({
  page,
  live,
}) => {
  live.away.add("pulse");
  await page.goto(live.url);
  await expect(page.locator(step("explanation"))).toContainText("49.195 Hz");
  await expect(page.locator(step("order"))).toContainText("40 MW");
  await expect(page.locator(step("verdict"))).toContainText("9,999 homes");
  await expect(page.locator(".statement")).toContainText(/For this event\s*0\.005161 ISL/);
});

test("any home of the island can be asked for by its number or its name", async ({ page, live }) => {
  await page.goto(live.url);
  const statement = page.locator(".statement");
  const members = page.locator("[data-service=members]");
  const field = page.getByLabel(/^Another home, 1 to 10,000/);
  await expect(statement).toContainText("Statement of home-00001");
  await field.fill("9876");
  await field.press("Enter");
  await expect(statement).toContainText("Statement of home-09876");
  await expect(members).toContainText("Nothing is paid to home-09876 for this event");
  await field.fill("home-00003");
  await page.getByRole("button", { name: "Show its statement" }).click();
  await expect(statement).toContainText("Statement of home-00003");
  await expect(statement).toContainText(/set aside: meter and evidence disagree\s*0\.005735 ISL/i);
  await expect(page.locator(step("payment"))).toHaveAttribute("data-state", "done");
  for (const nobody of ["0", "10001", "garage"]) {
    await field.fill(nobody);
    await field.press("Enter");
    await expect(page.getByText("The homes of this island are home-00001 to home-10000.")).toBeVisible();
    await expect(statement).toContainText("Statement of home-00003");
  }
  await field.fill("5");
  await field.press("Enter");
  await expect(members).toContainText("has nothing for this yet");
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
  const ledger = page.locator("[data-service=ledger]");
  await expect(ledger).toContainText("80,008");
  live.away.add("ledger");
  await expect(ledger).toContainText("has stopped answering. This is what it said last.");
  await expect(ledger).toContainText("80,008");
  live.away.delete("ledger");
  await expect(ledger).not.toContainText("This is what it said last");
  for (const [answer, words] of [
    [undefined, "has nothing for this any more"],
    [{ postings: "many" }, "answers in a form this page does not understand"],
  ] as const) {
    live.answers["ledger/v1/books"] = answer;
    await expect(ledger).toContainText(`${words}. This is what it said last.`);
    await expect(ledger).toContainText("80,008");
  }
});

test("an answer in an unknown form stays inside its panel", async ({ page, live }) => {
  live.answers["ledger/v1/books"] = { postings: "many" };
  await page.goto(live.url);
  await expect(page.locator("[data-service=ledger]")).toContainText("does not understand");
  await expect(page.locator("[data-service=members]")).toContainText("0.005161 ISL");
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

test("a stream that says nothing new is not live, and edge's value takes its place", async ({
  page,
  live,
}) => {
  await page.goto(live.url);
  await expect.poll(() => live.streams()).toBe(1);
  live.push(100_000_000, 50);
  live.push(101_000_000, 49.2);
  await expect(page.locator(".state")).toContainText("49.20 Hz");
  await expect(page.locator("[data-link=quiet]")).toContainText("sends nothing new");
  await expect(page.locator(".state")).toContainText("50.00 Hz");
  await expect(page.locator("circle.now")).toHaveCount(0);
  // The same picture again is no news either.
  live.push(101_000_000, 49.2);
  await page.waitForTimeout(500);
  await expect(page.locator("[data-link=quiet]")).toBeVisible();
  live.push(110_000_000, 49.9);
  live.push(111_000_000, 49.95);
  await expect(page.locator("[data-link=live]")).toBeVisible();
  await expect(page.locator(".state")).toContainText("49.95 Hz");
  expect((await page.locator("path.now").getAttribute("d"))?.match(/M/g)).toHaveLength(2);
  // With edge gone too, nobody knows the frequency.
  live.away.add("edge");
  await expect(page.locator("[data-link=quiet]")).toBeVisible();
  await expect(page.locator(".state")).not.toContainText("Frequency");
});

test("a screen reader hears that a run begins and that it is over, not every second of it", async ({
  page,
  live,
}) => {
  const state = live.answers["edge/v1/state"] as object;
  const at = (seconds: number) => {
    live.answers["edge/v1/state"] = {
      ...state,
      scenario_us: seconds * 1_000_000,
      trip: { case: "B", began_us: 100_000_000 },
    };
  };
  at(110);
  await page.goto(live.url);
  const form = page.locator(".trip-form");
  await expect(form).toContainText("It ends in 140 s");
  await form.locator("[role=status]").evaluate((status) => {
    const heard: (string | null)[] = [];
    Object.assign(window, { heard });
    new MutationObserver(() => heard.push(status.textContent)).observe(status, {
      childList: true,
      characterData: true,
      subtree: true,
    });
  });
  for (const second of [111, 112, 249]) {
    at(second);
    await expect(form).toContainText(`It ends in ${250 - second} s`);
  }
  at(251);
  await expect(form).toContainText("The last run is over.");
  expect(await page.evaluate(() => (window as unknown as { heard: string[] }).heard)).toEqual([
    "The last run is over.",
  ]);
});

test("the lights of the live island follow edge", async ({ page, live }) => {
  live.answers["edge/v1/state"] = {
    ...(live.answers["edge/v1/state"] as object),
    customers_cut_w: 80_000_000,
    scenario_us: 110_000_000,
    trip: { case: "A", began_us: 100_000_000 },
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
  await expect(page.locator("[data-step=explanation] .decide [role=status]")).toContainText(
    "Only a signed-in operator",
  );
  await page.getByLabel("Operator's password").fill("wrong");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.locator("[data-step=explanation] .decide [role=alert]")).toContainText(
    "not the password",
  );
  expect(await seriousFindings(page)).toEqual([]);
  live.reply = { status: 200, body: {} };
  await page.getByLabel("Operator's password").fill("right");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByLabel("Operator's password")).toHaveCount(0);
  await expect(page.locator("[data-step=explanation] .decide [role=status]")).toContainText(
    "You are signed in",
  );
  await page.getByRole("button", { name: "Reject" }).click();
  await expect(page.locator("[data-step=explanation] .decide [role=status]")).toContainText("Rejected.");
  expect(live.posts).toEqual([
    {
      path: "copilot/v1/proposals/proposal-2/decision",
      body: { outcome: "APPROVED", reason: "Seen and agreed" },
    },
    { path: "copilot/v1/session", body: { password: "wrong" } },
    { path: "copilot/v1/session", body: { password: "right" } },
    {
      path: "copilot/v1/proposals/proposal-2/decision",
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
