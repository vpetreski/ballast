import type { Page } from "@playwright/test";
import { makeOld } from "./old-phone.ts";
import {
  expect,
  island,
  landOutsideItsMap,
  mapIsExact,
  moveTo,
  namesCutOff,
  overflow,
  seriousFindings,
  test,
} from "./page.ts";

const MOMENT = /^Moment/;

test("the page plays the event by itself, and ends with 2,000 lights out on A and C and none on B", async ({
  page,
  demo,
}) => {
  await page.goto(demo.url);
  await expect(page.getByRole("button", { name: "Pause" })).toBeVisible();
  await page.getByText("Real time").click();
  // Patience for a busy machine: a frame longer than half a second counts as half a second.
  await expect(page.getByRole("button", { name: "Play again" })).toBeVisible({ timeout: 45_000 });
  await expect(island(page, "A")).toContainText("2,000");
  await expect(island(page, "B")).toContainText(/Lights out\s*0/);
  await expect(island(page, "C")).toContainText("2,000");
  await expect(page.getByText("Simulation of a fictional island")).toBeInViewport();
});

test("a visitor who moves the slider before the physics is there keeps the chosen moment", async ({
  page,
  demo,
}) => {
  const visitorMoved = Promise.withResolvers<void>();
  await page.route("**/*.wasm", async (route) => {
    await visitorMoved.promise;
    await route.continue();
  });
  await page.goto(demo.url);
  await moveTo(page, MOMENT, 1.32);
  visitorMoved.resolve();
  await expect(island(page, "A").locator(".out dd")).toHaveText(/^500 /); // the physics is there
  await expect(page.getByRole("button", { name: "Play", exact: true })).toBeVisible();
  await expect(page.getByRole("slider", { name: MOMENT })).toHaveValue("1.32");
});

test("the lights go out stage by stage, at the moments the physics gives", async ({ page, demo }) => {
  await page.goto(demo.url);
  for (const [at, out] of [
    [1.3, "0"],
    [1.32, "500"],
    [1.52, "1,000"],
    [1.7, "1,000"],
    [1.72, "2,000"],
    [0, "0"], // and backwards
  ] as const) {
    await moveTo(page, MOMENT, at);
    for (const name of ["A", "C"] as const)
      await expect(island(page, name).locator(".out dd")).toHaveText(new RegExp(`^${out} `));
    await expect(island(page, "B").locator(".out dd")).toHaveText(/^0 /);
  }
});

test("the drawn lights follow: A loses light, B does not", async ({ page, demo, browser, complaints }) => {
  await page.goto(demo.url);
  const judge = await browser.newPage();
  const light = async (name: "A" | "B") => {
    // The canvas is painted on the frame after the slider moved.
    await page.evaluate(
      () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))),
    );
    const before = complaints.length;
    const shot = await island(page, name).locator(".map").screenshot();
    // In WebKit, Playwright puts a style element into the page to take a picture, and our policy refuses it, as it should.
    const caused = complaints.splice(before);
    expect(caused.filter((text) => !text.startsWith("Refused to apply a stylesheet"))).toEqual([]);
    return judge.evaluate(async (data) => {
      const image = new Image();
      image.src = `data:image/png;base64,${data}`;
      await image.decode();
      const canvas = new OffscreenCanvas(image.width, image.height);
      const context = canvas.getContext("2d");
      context?.drawImage(image, 0, 0);
      const pixels = context?.getImageData(0, 0, image.width, image.height).data ?? [];
      let sum = 0;
      for (let n = 0; n < pixels.length; n += 4) sum += Math.max((pixels[n] ?? 0) - 60, 0);
      return sum;
    }, shot.toString("base64"));
  };
  await moveTo(page, MOMENT, 0.5);
  const before = { A: await light("A"), B: await light("B") };
  await moveTo(page, MOMENT, 3);
  const after = { A: await light("A"), B: await light("B") };
  expect(after.A / before.A).toBeGreaterThan(0.65);
  expect(after.A / before.A).toBeLessThan(0.92);
  expect(after.B / before.B).toBeCloseTo(1, 2);
});

test("the controls compute a new island at once, and the page admits when the cloud works", async ({
  page,
  demo,
}) => {
  await page.goto(demo.url);
  await expect(page.locator(".verdict")).toContainText("as many as with no homes at all");
  await moveTo(page, "Cloud round trip", 0.5);
  await expect(page.locator(".verdict")).toContainText("the cloud is good enough");
  await expect(island(page, "C").locator(".out dd")).toHaveText(/^0 /);
  await moveTo(page, "Cloud round trip", 3);
  await moveTo(page, "Inertia", 9.5);
  await expect(page.locator(".verdict")).toContainText("the cloud is good enough");
  await expect(page.locator(".boundary")).toContainText(
    "With an inertia of 9.5 s, the cloud is good enough at every round trip",
  );
  await page.getByRole("button", { name: "Back to the usual island" }).click();
  await expect(island(page, "C").locator(".out dd")).toHaveText(/^2,000 /);
});

test("the map becomes exact, agrees with the islands, and sets the controls", async ({ page, demo }) => {
  await page.goto(demo.url);
  const map = page.locator(".paper");
  await mapIsExact(page);
  await expect(page.locator(".boundary")).toContainText(
    "With an inertia of 3.0 s, the cloud is good enough up to a round trip of 0.60 s",
  );
  await moveTo(page, "Cloud round trip", 0.6);
  await expect(island(page, "C").locator(".out dd")).toHaveText(/^0 /);
  await moveTo(page, "Cloud round trip", 0.65);
  await expect(island(page, "C").locator(".out dd")).toHaveText(/^500 /);

  // Between two rows of the map, where a neighbour's result would be wrong.
  const kept = async () => (await island(page, "C").locator(".out dd").textContent())?.startsWith("0 ");
  for (const inertia of [2.5, 3.1, 4.7]) {
    await moveTo(page, "Inertia", inertia);
    const sentence = page.locator(".boundary p[aria-live]");
    await expect(sentence).toContainText(`With an inertia of ${inertia} s`);
    const text = await sentence.textContent();
    const longest = Number(/up to a round trip of (\S+) s/.exec(text ?? "")?.[1]);
    await moveTo(page, "Cloud round trip", longest);
    expect(await kept(), `${text}`).toBe(true);
    await moveTo(page, "Cloud round trip", longest + 0.05);
    expect(await kept(), `${text}`).toBe(false);
  }

  await map.scrollIntoViewIfNeeded();
  const box = await map.boundingBox();
  if (!box) throw new Error("the map is not on the page");
  await page.mouse.move(box.x + box.width / 2, box.y + 0.5);
  await page.mouse.down();
  await page.mouse.up();
  await expect(page.getByRole("slider", { name: "Cloud round trip" })).toHaveValue("1.5");
  await expect(page.getByRole("slider", { name: "Inertia" })).toHaveValue("10");
});

test("everything works from the keyboard", async ({ page, demo, browserName }) => {
  test.skip(browserName === "webkit", "a phone has no Tab key");
  await page.goto(demo.url);
  const focused = () =>
    page.evaluate(
      () => document.activeElement?.getAttribute("aria-label") ?? document.activeElement?.textContent ?? "",
    );
  const reach = async (what: RegExp) => {
    for (let n = 0; n < 30; n++) {
      if (what.test(await focused())) return;
      await page.keyboard.press("Tab");
    }
    throw new Error(`Tab never reached ${what}`);
  };
  await reach(/^Pause/);
  await page.keyboard.press("Space");
  await expect(page.getByRole("button", { name: "Play", exact: true })).toBeVisible();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter"); // Reset
  await expect(page.locator(".clock")).toContainText("−0.50 s");
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Shift+Tab");
  expect(await focused()).toMatch(MOMENT);
  await page.keyboard.press("ArrowRight");
  await expect(page.locator(".clock")).toContainText("−0.48 s");
  await page.keyboard.press("End");
  await expect(page.locator(".clock")).toContainText("+9.00 s");
});

test("asked for less motion, it shows the result and does not play by itself", async ({ page, demo }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(demo.url);
  await expect(page.getByRole("button", { name: "Play again" })).toBeVisible();
  await expect(island(page, "A").locator(".out dd")).toHaveText(/^2,000 /);
});

test("without WebGL the lights are drawn on a plain canvas", async ({ page, demo }) => {
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (
      this: HTMLCanvasElement,
      kind: string,
      ...rest: unknown[]
    ) {
      return kind === "webgl2" ? null : Reflect.apply(original, this, [kind, ...rest]);
    } as typeof original;
  });
  await page.goto(demo.url);
  await expect(page.locator("canvas.lights")).toHaveAttribute("data-painter", "canvas");
  await moveTo(page, MOMENT, 3);
  await expect(island(page, "A").locator(".out dd")).toHaveText(/^2,000 /);
});

/** A test machine without a graphics card would draw on the plain canvas, and a drawn frame is gone before it can be read. */
const keepWebglReadable = (page: Page) =>
  page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (
      this: HTMLCanvasElement,
      kind: string,
      wishes?: object,
    ) {
      const asked = { ...wishes, failIfMajorPerformanceCaveat: false, preserveDrawingBuffer: true };
      return Reflect.apply(original, this, [kind, kind === "webgl2" ? asked : wishes]);
    } as typeof original;
  });

test("every drawn pixel is a colour that any screen can show", async ({ page, demo }) => {
  await keepWebglReadable(page);
  await page.goto(demo.url);
  await expect(page.locator("canvas.lights")).toHaveAttribute("data-painter", "webgl");
  await moveTo(page, MOMENT, 3);
  const { lit, impossible } = await page.locator("canvas.lights").evaluate(async (canvas) => {
    await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
    const gl = (canvas as HTMLCanvasElement).getContext("webgl2");
    if (!gl) throw new Error("no WebGL");
    const pixels = new Uint8Array(gl.drawingBufferWidth * gl.drawingBufferHeight * 4);
    gl.readPixels(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    const found = { lit: 0, impossible: 0 };
    for (let n = 0; n < pixels.length; n += 4) {
      const [red = 0, green = 0, blue = 0, alpha = 0] = pixels.subarray(n, n + 4);
      const brightest = Math.max(red, green, blue);
      if (brightest > 60) found.lit++;
      if (brightest > alpha) found.impossible++;
    }
    return found;
  });
  expect(lit).toBeGreaterThan(10_000);
  expect(impossible).toBe(0);
});

test("the lights do not blink when the window changes its size", async ({ page, demo }) => {
  await keepWebglReadable(page);
  await page.goto(demo.url);
  await expect(page.locator("canvas.lights")).toHaveAttribute("data-painter", "webgl");
  // This observer is newer than the page's own, so it sees what the browser is about to show.
  await page.evaluate(() => {
    const seen: number[] = [];
    Object.assign(window, { seen });
    new ResizeObserver(() => {
      const gl = document.querySelector<HTMLCanvasElement>("canvas.lights")?.getContext("webgl2");
      if (!gl) return;
      const pixels = new Uint8Array(gl.drawingBufferWidth * gl.drawingBufferHeight * 4);
      gl.readPixels(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
      seen.push(pixels.filter((value) => value > 60).length);
    }).observe(document.querySelector(".islands") as Element);
  });
  const { width, height } = page.viewportSize() ?? { width: 800, height: 600 };
  const seen = () => page.evaluate(() => (window as unknown as { seen: number[] }).seen);
  for (const less of [20, 40, 60]) {
    const before = (await seen()).length;
    await page.setViewportSize({ width: width - less, height: height - less });
    await expect.poll(async () => (await seen()).length).toBeGreaterThan(before);
  }
  expect(Math.min(...(await seen()))).toBeGreaterThan(10_000);
});

test("the name of the power station stands clear of the text above it", async ({ page, demo, isMobile }) => {
  test.skip(isMobile, "the name is not shown on a small screen");
  await page.goto(demo.url);
  for (const [width, height] of [
    [1024, 768],
    [1440, 810],
    [1572, 810],
    [2560, 1300],
  ] as const) {
    await page.setViewportSize({ width, height });
    for (const name of ["A", "B", "C"] as const) {
      const text = await island(page, name).locator("header").boundingBox();
      const label = await island(page, name).locator(".station text").boundingBox();
      expect(label?.y, `${name} at ${width} by ${height}`).toBeGreaterThanOrEqual(
        (text?.y ?? 0) + (text?.height ?? 0),
      );
    }
  }
});

test("a phone that lacks the newest features shows everything", async ({ page, demo }) => {
  await makeOld(page);
  await page.goto(demo.url);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible(); // an empty page fails here, at once
  await moveTo(page, MOMENT, 3);
  await expect(island(page, "A").locator(".out dd")).toHaveText(/^2,000 /);
  await expect(island(page, "B").locator(".out dd")).toHaveText(/^0 /);
  await mapIsExact(page); // the worker is an old phone too
  await expect(page.locator(".boundary")).toContainText("up to a round trip of 0.60 s");
});

test("an error while drawing leaves an explanation, not an empty page", async ({
  page,
  demo,
  complaints,
}) => {
  await makeOld(page, "Float32Array.prototype.entries = () => { throw new Error('broken on purpose'); };");
  await page.goto(demo.url);
  await expect(page.getByRole("alert")).toContainText("could not start in your browser");
  await expect(page.getByRole("link", { name: "article" })).toBeVisible();
  expect(complaints.splice(0).join()).toContain("broken on purpose");
});

for (const [width, height] of [
  [667, 331],
  [734, 343],
  [863, 360],
] as const) {
  test(`a phone on its side, ${width} by ${height}, shows the three islands on one screen`, async ({
    page,
    demo,
  }) => {
    await page.setViewportSize({ width, height });
    await page.goto(demo.url);
    const maps = await page
      .locator(".map")
      .evaluateAll((all) => all.map((e) => e.getBoundingClientRect().toJSON()));
    const [first] = maps;
    expect(maps).toHaveLength(3);
    for (const map of maps) {
      expect(map.top).toBeCloseTo(first.top, 0);
      expect(map.width).toBeGreaterThan(150);
      expect(map.right).toBeLessThan(width - 8);
    }
    const stage = await page.locator(".islands").boundingBox();
    expect(stage?.height).toBeLessThan(height - 40); // the line at the top stays in view
  });
}

test("on a phone held upright no island touches the edge of the screen", async ({ page, demo }) => {
  await page.goto(demo.url);
  for (const width of [320, 390, 430]) {
    await page.setViewportSize({ width, height: 700 });
    for (const land of await page.locator(".land").all()) {
      const box = await land.boundingBox();
      expect((box?.x ?? 0) + (box?.width ?? 999)).toBeLessThanOrEqual(width - 8);
    }
  }
});

test("without the physics it says so, and stays a page", async ({ page, demo }) => {
  await page.route("**/*.wasm", (route) => route.abort());
  await page.goto(demo.url);
  await expect(page.getByRole("alert")).toContainText("could not start the physics");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
});

test("it leads to the code and to the article", async ({ page, demo }) => {
  await page.goto(demo.url);
  await expect(page.getByRole("link", { name: /Code/ })).toHaveAttribute(
    "href",
    "https://github.com/vpetreski/ballast",
  );
  await expect(page.getByRole("link", { name: "Article" })).toHaveAttribute(
    "href",
    "https://vanja.io/ballast/",
  );
});

test("the trace marks every cut once, also after it had no size", async ({ page, demo }) => {
  await page.goto(demo.url);
  // Three cuts on A and three on C, each drawn once in the faint and once in the full curves.
  await expect(page.locator(".trace .notch")).toHaveCount(12);
  const show = (display: string) =>
    page.locator(".trace").evaluate(async (trace: HTMLElement, value) => {
      trace.style.display = value;
      await new Promise((done) => setTimeout(done, 300));
    }, display);
  await show("none");
  await show("");
  await expect(page.locator(".trace .notch")).toHaveCount(12);
});

for (const width of [320, 390, 734, 1024, 1440, 2560]) {
  test(`at ${width} px: nothing serious from axe, nothing wider than the screen`, async ({ page, demo }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto(demo.url);
    await mapIsExact(page);
    expect(await seriousFindings(page)).toEqual([]);
    expect(await overflow(page)).toBe(0);
    expect(await landOutsideItsMap(page)).toEqual([]);
    await moveTo(page, MOMENT, 9);
    expect(await namesCutOff(page)).toEqual([]);
  });
}
