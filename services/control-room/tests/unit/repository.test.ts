import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { scenario } from "../../scripts/scenario.ts";
import copy from "../../src/scenario.json" with { type: "json" };

const read = (path: string) => readFileSync(new URL(`../../${path}`, import.meta.url), "utf8");

test("the copied numbers are those of scenario/island.toml", () => expect(copy).toEqual(scenario()));

test("nginx and Vercel send the same security headers", () => {
  const vercel = JSON.parse(read("vercel.json")) as {
    headers: { headers: { key: string; value: string }[] }[];
  };
  const nginx = read("nginx.conf");
  const [everywhere] = vercel.headers;
  expect(everywhere?.headers.length).toBeGreaterThan(4);
  for (const { key, value } of everywhere?.headers ?? []) {
    expect(nginx).toContain(`add_header ${key} "${value}" always;`);
  }
});
