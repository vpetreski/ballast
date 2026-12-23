import "./physics.ts";
import { expect, test } from "vitest";
import { outcomeOf, type Settings, simulateAll } from "../../src/physics/run.ts";
import { USUAL } from "../../src/stage/Controls.tsx";
import { boundary, narrate, verdict } from "../../src/words.ts";

const judge = (change: Partial<Settings>) => {
  const settings = { ...USUAL, ...change };
  const runs = simulateAll(settings);
  return verdict({ A: outcomeOf(runs.A), B: outcomeOf(runs.B), C: outcomeOf(runs.C) }, settings.homesMw);
};

test("the usual island: the cloud saves nothing", () => {
  expect(judge({})).toMatch(
    /Alone, they keep every light on\. Through the cloud, 2,000 go out, as many as with no homes/,
  );
});

test("the page says so when the cloud does work", () => {
  expect(judge({ roundTripS: 0.5 })).toMatch(/the cloud is good enough/);
  expect(judge({ inertiaS: 9.5, roundTripS: 3 })).toMatch(/the cloud is good enough/);
});

test("the page says so when even the homes alone are not enough, or are not there", () => {
  expect(judge({ inertiaS: 1 })).toMatch(/too much even for homes that act by themselves: 500 lights/);
  expect(judge({ homesMw: 0 })).toMatch(/the three islands are the same/);
  expect(judge({ homesMw: 10 })).toMatch(/makes no difference: 2,000/);
});

test("the story is told in sentences that change only with the facts", () => {
  expect(narrate(-0.1, { A: 0, B: 0, C: 0 })).toMatch(/All lights are on/);
  expect(narrate(0.5, { A: 0, B: 0, C: 0 })).toMatch(/60 MW/);
  expect(narrate(2, { A: 80, B: 0, C: 80 })).toBe(
    "To save the rest, relays have cut 20 % of the demand on A and C. B keeps every light on.",
  );
  expect(narrate(2, { A: 80, B: 0, C: 20 })).toMatch(/20 % and 5 % of the demand on A and C/);
  expect(narrate(2, { A: 110, B: 20, C: 110 })).toMatch(
    /27\.5 %, 5 % and 27\.5 % of the demand on A, B and C\.$/,
  );
  expect(narrate(2, { A: 80, B: 0, C: 0 })).toMatch(/B and C keep every light on/);
});

test("the map in words, and never a cloud that is to blame for what the homes cannot do", () => {
  expect(boundary(3, 40, 0.6)).toMatch(/3\.0 s, the cloud is good enough up to a round trip of 0\.60 s/);
  expect(boundary(9.2, 40, 3)).toMatch(/every round trip on this map/);
  expect(boundary(1, 40, null)).toMatch(/lights go out even where every home acts by itself/);
  expect(boundary(3, 0, null)).toBe("No home has sold any power, so the cloud has nothing to command.");
});
