// Every sentence that depends on a result. Kept away from the components so that tests can read them.
import type { CaseName, Outcome } from "./physics/run.ts";
import { ROUND_TRIP } from "./physics/sweep.ts";
import scenario from "./scenario.json" with { type: "json" };
import { lightsOut } from "./stage/island.ts";

export const count = (value: number): string => value.toLocaleString("en-US");
export const hertz = (value: number): string => value.toFixed(2);
export const seconds = (value: number): string =>
  `${value < 0 ? "−" : value > 0 ? "+" : ""}${Math.abs(value).toFixed(2)}`;
export const percent = (cutMw: number): string =>
  `${((cutMw / scenario.demandMw) * 100).toLocaleString("en-US", { maximumFractionDigits: 1 })} %`;
export const lights = (cutMw: number): number => lightsOut(cutMw, scenario.demandMw);

const list = (names: string[]) =>
  names.length > 2 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names.join(" and ");

/** What is happening at this moment, in one line. It changes only when something does, so a screen reader can follow. */
export function narrate(time: number, cutMw: Record<CaseName, number>): string {
  if (time < 0) return "Supply and demand are equal. All lights are on.";
  const dark = (["A", "B", "C"] as const).filter((name) => cutMw[name] > 0);
  if (dark.length === 0) {
    return `The largest unit is gone, and ${scenario.lostMw} MW with it. The frequency reacts at once.`;
  }
  const cuts = [...new Set(dark.map((name) => percent(cutMw[name])))];
  const lost = cuts.length === 1 ? cuts[0] : list(dark.map((name) => percent(cutMw[name])));
  const kept = (["A", "B", "C"] as const).filter((name) => cutMw[name] === 0);
  const rest =
    kept.length > 0 ? ` ${list([...kept])} ${kept.length > 1 ? "keep" : "keeps"} every light on.` : "";
  return `To save the rest, relays have cut ${lost} of the demand on ${list([...dark])}.${rest}`;
}

/** The map in one sentence, for the place the visitor is at. */
export function boundary(inertiaS: number, homesMw: number, longest: number | null): string {
  if (homesMw === 0) return "No home has sold any power, so the cloud has nothing to command.";
  const at = `With an inertia of ${inertiaS.toFixed(1)} s, `;
  if (longest === null) {
    return `${at}lights go out even where every home acts by itself. No cloud is fast enough to change that.`;
  }
  if (longest === ROUND_TRIP.max) return `${at}the cloud is good enough at every round trip on this map.`;
  return `${at}the cloud is good enough up to a round trip of ${longest.toFixed(2)} s.`;
}

/** What the settings lead to, once the event is over. */
export function verdict(outcome: Record<CaseName, Outcome>, homesMw: number): string {
  const [a, b, c] = [lights(outcome.A.cutMw), lights(outcome.B.cutMw), lights(outcome.C.cutMw)];
  if (homesMw === 0) return "No home has sold any power, so the three islands are the same.";
  if (b === 0 && c === 0) {
    return "With these settings the cloud is good enough. C keeps every light on, just like B.";
  }
  const cloud = c === a ? `${count(c)} go out, as many as with no homes at all` : `${count(c)} go out`;
  if (b === 0)
    return `The same homes, the same power. Alone, they keep every light on. Through the cloud, ${cloud}.`;
  if (b === c) return `Here the way of control makes no difference: ${count(b)} lights go out on B and on C.`;
  return `This is too much even for homes that act by themselves: ${count(b)} lights go out on B. Through the cloud, ${cloud}.`;
}
