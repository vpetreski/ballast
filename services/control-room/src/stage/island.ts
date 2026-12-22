// The drawing of the island: a coastline, towns, roads and ten thousand lights. All of it is invented, and the same on
// every visit. The physics knows nothing of it: it says how much demand is cut and when, never where.

export const LIGHTS = 10_000;
/**
 * A real grid does not switch off single houses. It opens feeders, and a neighbourhood goes dark. 2.5 % of the demand is
 * the largest feeder that every relay stage of the scenario (5, 7.5 and 10 %) is a whole number of.
 */
export const LIGHTS_PER_FEEDER = 250;

export interface Light {
  /** Position in a box one wide and one high. */
  x: number;
  y: number;
  /** Place in the order of cutting, 0 to 9999: this light is out once more than `rank` lights are out. */
  rank: number;
  /** 0 to 1, for the eye only. */
  brightness: number;
  warmth: number;
}

type Point = [x: number, y: number];

/** Mulberry32. Seeded, because the island must look the same on every machine and in every test. */
function dice(seed: number) {
  let state = seed;
  const next = () => {
    state = (state + 0x6d2b79f5) | 0;
    let t = Math.imul(state ^ (state >>> 15), 1 | state);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 2 ** 32;
  };
  const gauss = () => Math.sqrt(-2 * Math.log(1 - next())) * Math.cos(2 * Math.PI * next());
  return { next, gauss };
}

/** Distance from the middle to the coast in the direction `angle`. */
function coast(angle: number): number {
  const bay = (at: number, width: number, depth: number) => {
    const off = Math.atan2(Math.sin(angle - at), Math.cos(angle - at)) / width;
    return depth * Math.exp(-off * off);
  };
  const waves: [times: number, height: number, shift: number][] = [
    [2, 0.13, 0.5],
    [3, 0.09, 2.1],
    [5, 0.055, 0.7],
    [8, 0.03, 4.0],
    [13, 0.022, 1.3],
    [23, 0.013, 5.2],
    [41, 0.008, 2.6],
    [67, 0.005, 0.4],
  ];
  const wavy = waves.reduce(
    (sum, [times, height, shift]) => sum + height * Math.sin(times * angle + shift),
    0.8,
  );
  return wavy - bay(1.12, 0.2, 0.3) - bay(3.75, 0.13, 0.17) - bay(5.35, 0.1, 0.13);
}

/** The point `share` of the way from the middle to the coast. */
const polar = (angle: number, share: number): Point => {
  const r = coast(angle) * share;
  return [Math.cos(angle) * r, Math.sin(angle) * r];
};

const TILT = -0.42;
const turned = ([x, y]: Point): Point => {
  const [long, high] = [x * 1.14, y];
  return [long * Math.cos(TILT) - high * Math.sin(TILT), long * Math.sin(TILT) + high * Math.cos(TILT)];
};
const SHORE = Array.from({ length: 720 }, (_, n) => turned(polar((n / 720) * 2 * Math.PI, 1)));
const extent = (axis: 0 | 1) => {
  const values = SHORE.map((p) => p[axis]);
  const low = Math.min(...values);
  return { low, size: Math.max(...values) - low };
};
const [ACROSS, DOWN] = [extent(0), extent(1)];

/** Width over height of the box the island is drawn in. The coast touches all four sides of it. */
export const ASPECT = ACROSS.size / DOWN.size;

/** From the round world the island is made in to the box it is drawn in. */
const boxed = ([x, y]: Point): Point => [(x - ACROSS.low) / ACROSS.size, (y - DOWN.low) / DOWN.size];
const place = (point: Point): Point => boxed(turned(point));

const onLand = ([x, y]: Point) => Math.hypot(x, y) < coast(Math.atan2(y, x)) - 0.018;

export const coastline: Point[] = SHORE.map(boxed);

/** Where the largest unit stands: on the shore, away from the towns. */
export const POWER_STATION: Point = place(polar(5.62, 0.94));

interface Town {
  at: Point;
  radius: number;
  share: number;
  /** The direction of its streets. */
  grid: number;
}

const TOWNS: Town[] = [
  { at: polar(1.12, 0.66), radius: 0.27, share: 0.27, grid: 0.35 },
  { at: polar(1.75, 0.76), radius: 0.12, share: 0.08, grid: 0.1 },
  { at: polar(0.42, 0.76), radius: 0.14, share: 0.1, grid: 0.9 },
  { at: polar(2.6, 0.78), radius: 0.16, share: 0.12, grid: 0.6 },
  { at: polar(3.75, 0.72), radius: 0.13, share: 0.09, grid: 0.2 },
  { at: polar(4.7, 0.78), radius: 0.11, share: 0.06, grid: 1.2 },
  { at: polar(5.35, 0.68), radius: 0.1, share: 0.05, grid: 0.5 },
  { at: polar(3.1, 0.3), radius: 0.08, share: 0.03, grid: 0.8 },
  { at: polar(0.2, 0.25), radius: 0.07, share: 0.025, grid: 0.3 },
];

function layOut(): Point[] {
  const { next, gauss } = dice(1959);
  const points: Point[] = [];
  const add = (count: number, make: () => Point) => {
    for (let left = count; left > 0; ) {
      const point = make();
      if (!onLand(point)) continue;
      points.push(point);
      left -= 1;
    }
  };
  for (const town of TOWNS) {
    // Streets at uneven distances, denser towards the middle, most of them along the town's own direction.
    const streets = Array.from({ length: Math.round(130 * town.radius) + 6 }, () => ({
      side: gauss() * town.radius * 0.55,
      along: next() < 0.6,
    }));
    add(Math.round(town.share * LIGHTS), () => {
      let along = gauss() * town.radius * 0.6;
      let across = gauss() * town.radius * 0.5;
      const street = next() < 0.72 ? streets[Math.floor(next() * streets.length)] : undefined;
      if (street?.along) across = street.side + gauss() * 0.0016;
      else if (street) along = street.side + gauss() * 0.0016;
      const [cos, sin] = [Math.cos(town.grid), Math.sin(town.grid)];
      return [town.at[0] + along * cos - across * sin, town.at[1] + along * sin + across * cos];
    });
  }
  // The coast road, and two roads over the hills.
  add(800, () => {
    const [x, y] = polar(next() * 2 * Math.PI, 0.865);
    return [x + gauss() * 0.006, y + gauss() * 0.006];
  });
  const over = (from: Town | undefined, via: Town | undefined, to: Town | undefined): Point => {
    const t = next();
    const mix = (axis: 0 | 1) =>
      (1 - t) ** 2 * (from?.at[axis] ?? 0) +
      2 * t * (1 - t) * (via?.at[axis] ?? 0) +
      t * t * (to?.at[axis] ?? 0);
    return [mix(0) + gauss() * 0.005, mix(1) + gauss() * 0.005];
  };
  add(280, () => over(TOWNS[0], TOWNS[7], TOWNS[4]));
  add(220, () => over(TOWNS[2], TOWNS[8], TOWNS[6]));
  // Farms and hamlets, thinner towards the hills in the middle.
  const hamlets = Array.from({ length: 70 }, () =>
    polar(next() * 2 * Math.PI, 0.35 + 0.6 * Math.sqrt(next())),
  );
  add(LIGHTS - points.length, () => {
    if (next() < 0.35) return polar(next() * 2 * Math.PI, 0.3 + 0.67 * Math.sqrt(next()));
    const [x, y] = hamlets[Math.floor(next() * hamlets.length)] ?? [0, 0];
    return [x + gauss() * 0.014, y + gauss() * 0.014];
  });
  return points;
}

/** Splits the lights into neighbourhoods of exactly LIGHTS_PER_FEEDER, by halving the map again and again. */
function feeders(members: Point[]): Point[][] {
  const count = members.length / LIGHTS_PER_FEEDER;
  if (count <= 1) return [members];
  const span = (axis: 0 | 1) => {
    const values = members.map((p) => p[axis]);
    return Math.max(...values) - Math.min(...values);
  };
  const axis = span(0) > span(1) ? 0 : 1;
  const sorted = members.toSorted((a, b) => a[axis] - b[axis]);
  const middle = Math.floor(count / 2) * LIGHTS_PER_FEEDER;
  return [...feeders(sorted.slice(0, middle)), ...feeders(sorted.slice(middle))];
}

export function lights(): Light[] {
  const { next } = dice(2019);
  const shuffled = feeders(layOut())
    .map((members) => ({ members, at: next() }))
    .sort((a, b) => a.at - b.at);
  return shuffled.flatMap(({ members }, turn) =>
    members.map((point, n) => {
      const [x, y] = place(point);
      return {
        x,
        y,
        rank: turn * LIGHTS_PER_FEEDER + n,
        brightness: 0.35 + 0.65 * next() ** 1.6,
        warmth: next(),
      };
    }),
  );
}

/** How many of the ten thousand lights are out when this much demand is cut. */
export const lightsOut = (cutMw: number, demandMw: number): number => Math.round((cutMw / demandMw) * LIGHTS);
