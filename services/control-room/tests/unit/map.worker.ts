// A part of the work of map.test.ts: compares what the page writes about the map with island C, place by place.
import { parentPort, workerData } from "node:worker_threads";
import { outcomeOf, simulate } from "../../src/physics/run.ts";
import {
  cutThroughCloud,
  inertiaWhereCloudAlwaysWorks,
  longestGoodRoundTrip,
} from "../../src/physics/sweep.ts";
import { boundary } from "../../src/words.ts";
import "./physics.ts";

export interface Places {
  homesMw: number[];
  inertiaS: number[];
  roundTripS: number[];
}

/** The round trips at which the sentence says that C keeps its lights. */
function promised(sentence: string): (roundTripS: number) => boolean {
  const upTo = /good enough up to a round trip of (\d\.\d\d) s\.$/.exec(sentence)?.[1];
  if (upTo) return (roundTripS) => roundTripS <= Number(upTo);
  return () => /good enough at every round trip/.test(sentence);
}

const { homesMw: homes, inertiaS: inertias, roundTripS: roundTrips } = workerData as Places;
const wrong: string[] = [];
let compared = 0;
for (const homesMw of homes) {
  const always = inertiaWhereCloudAlwaysWorks(homesMw);
  for (const inertiaS of inertias) {
    const sentence = boundary(inertiaS, homesMw, longestGoodRoundTrip(homesMw, inertiaS));
    const kept = promised(sentence);
    const here = `${homesMw} MW, ${inertiaS} s: ${sentence}`;
    for (const roundTripS of roundTrips) {
      compared++;
      const lit = cutThroughCloud({ homesMw, inertiaS, roundTripS }) === 0;
      if (lit !== kept(roundTripS)) wrong.push(`${here} But at ${roundTripS} s C is ${lit ? "lit" : "cut"}.`);
    }
    if (roundTrips.every(kept) !== (always !== null && inertiaS >= always)) {
      wrong.push(`${here} But it always works from ${always} s.`);
    }
    const alone = outcomeOf(simulate("B", { homesMw, inertiaS, roundTripS: 0 })).cutMw === 0;
    if (/even where every home acts by itself/.test(sentence) && alone) wrong.push(`${here} But B is lit.`);
  }
}
parentPort?.postMessage({ compared, wrong });
