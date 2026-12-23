// Serves a build with the headers of vercel.json, and plays the services behind the live page. One server per test, so a
// test can take a service away without disturbing the others.

import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { createServer, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import { extname } from "node:path";

const TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".wasm": "application/wasm",
  ".woff2": "font/woff2",
  ".txt": "text/plain",
};

const here = (path: string) => new URL(`../../${path}`, import.meta.url);
const { headers } = JSON.parse(readFileSync(here("vercel.json"), "utf8")) as {
  headers: { headers: { key: string; value: string }[] }[];
};
const SECURITY = Object.fromEntries((headers[0]?.headers ?? []).map(({ key, value }) => [key, value]));

/** Two events, each in the period of its own award. The newer one is what the page shows first. */
export const EVENT = "a3f09b1c22d4e5f6";
export const EARLIER = "0c51d7e2b8a94f30";
const US = 1_000_000;
const PERIOD_US = 14_400 * US;
const BEGAN_US = PERIOD_US + 100 * US;
export const award = (number: number, awarded_w: number, price: number) => ({
  award_id: `award-${number}`,
  period_start_us: (number - 1) * PERIOD_US,
  period_end_us: number * PERIOD_US,
  awarded_w,
  availability_price_micros_per_mw_h: price * US,
  utilisation_price_micros_per_mwh: 180 * US,
  currency: "ISL",
});
const awards = [award(1, 36_000_000, 10), award(2, 40_000_000, 12)] as const;
const order = (of: ReturnType<typeof award>, status: string, confirmed_w: number) => ({
  ...of,
  status,
  snapshot: { homes: 10_000, target_w: of.awarded_w, ceiling_w: of.awarded_w * 1.05 },
  curve: { deadband_uhz: 15_000, full_at_uhz: 500_000 },
  asked_w: confirmed_w,
  confirmed_w,
  committed_w: confirmed_w,
  failed_homes: 3,
});

const JOULES: Record<string, { evidence_j: number; metered_j: number; accepted_j: number }> = {
  DELIVERED: { evidence_j: 114_700, metered_j: 114_700, accepted_j: 114_700 },
  DISPUTED: { evidence_j: 172_000, metered_j: 114_700, accepted_j: 0 },
  ABSENT: { evidence_j: 0, metered_j: 114_700, accepted_j: 0 },
};
/** The answer of dispatch about 10,000 homes, of which the first ones after home-00002 are not DELIVERED. */
const judged = (event_id: string, award_id: string, odd: string, howMany: number) => {
  const deliveries = Array.from({ length: 10_000 }, (_, n) => {
    const verdict = n >= 2 && n < 2 + howMany ? odd : "DELIVERED";
    return {
      device_id: `home-${String(n + 1).padStart(5, "0")}`,
      verdict,
      owed_j: 114_700,
      ...JOULES[verdict],
    };
  });
  const accepted_j = (10_000 - howMany) * 114_700;
  const manifest = { award_id, deliveries: 10_000, accepted_j, deliveries_sha256: "9f2c7a10".repeat(8) };
  return { event_id, settled: true, manifest, deliveries };
};

const line = (award_id: string, event_id: string | null, kind: string, amount_micros: number) => ({
  award_id,
  event_id,
  kind,
  amount_micros,
});
const statement = (device_id: string, lines: object[], held: object[] = []) => ({
  device_id,
  currency: "ISL",
  total_micros: 1,
  lines,
  held: { total_micros: 1, lines: held },
});
const standingReady = [
  line("award-1", null, "AVAILABILITY", 144_000),
  line("award-1", null, "FEE", -14_400),
  line("award-2", null, "AVAILABILITY", 192_000),
  line("award-2", null, "FEE", -19_200),
];
const earlierEnergy = [line("award-1", EARLIER, "UTILISATION", 4_100), line("award-1", EARLIER, "FEE", -410)];

/** What each service answers, by service and path. A test may change it at any time. */
export const answers = (): Record<string, unknown> => ({
  "edge/v1/state": {
    homes: 10_000,
    armed: 10_000,
    frequency_uhz: 50_000_000,
    homes_w: 0,
    customers_cut_w: 0,
    scenario_us: BEGAN_US + 312 * US,
    clock: { wall_us: 1, scenario_us: 0, speed_milli: 1000, revision: 1 },
    trip: { case: "B", began_us: BEGAN_US, recorded_until_us: BEGAN_US + 150 * US },
    faults: { lying_device: null, clock_skew_device: null, wrong_curve_share: 0 },
    gateway: { streams: 100, unconfirmed: 0, readings_sent: 1, readings_dropped: 0 },
    physics: { behind_us: 0, step_ns: 29_000 },
  },
  "pulse/v1/events": [
    {
      event_id: EVENT,
      phase: "CLOSED",
      opened_at_us: BEGAN_US + 5_200_000,
      closed_at_us: BEGAN_US + 86 * US,
      nadir_uhz: 49_194_874,
      nadir_at_us: BEGAN_US + 7_300_000,
      rocof_uhz_per_s: -1_190_000,
    },
    {
      event_id: EARLIER,
      phase: "CLOSED",
      opened_at_us: 3_600 * US,
      closed_at_us: 3_660 * US,
      nadir_uhz: 49_301_220,
      nadir_at_us: 3_602 * US,
      rocof_uhz_per_s: -980_000,
    },
  ],
  "market/v1/awards": [...awards],
  "dispatch/v1/awards/award-1": order(awards[0], "RELEASED", 0),
  "dispatch/v1/awards/award-2": order(awards[1], "ARMED", 40_000_000),
  [`dispatch/v1/events/${EVENT}/deliveries`]: judged(EVENT, "award-2", "DISPUTED", 1),
  [`dispatch/v1/events/${EARLIER}/deliveries`]: judged(EARLIER, "award-1", "ABSENT", 10),
  "ledger/v1/books": {
    postings: 80_008,
    sum_micros: 0,
    unbalanced_entries: 0,
    settled_events: 2,
    waiting_events: 0,
    parked_events: [],
    rejected_messages: 0,
    unpublished_postings: 0,
  },
  "ledger/v1/accounts/operator": {
    account_id: "operator",
    balance_micros: { ISL: -3_458_309_000 },
    newest_entries: [
      { ...line("award-2", EVENT, "UTILISATION", -57_350_000), currency: "ISL" },
      { ...line("award-2", "", "AVAILABILITY", -1_920_000_000), currency: "ISL" },
      { ...line("award-1", EARLIER, "UTILISATION", -40_959_000), currency: "ISL" },
      { ...line("award-1", "", "AVAILABILITY", -1_440_000_000), currency: "ISL" },
    ],
  },
  "members/v1/statements/home-00001": statement("home-00001", [
    ...standingReady,
    ...earlierEnergy,
    line("award-2", EVENT, "UTILISATION", 5_735),
    line("award-2", EVENT, "FEE", -574),
  ]),
  "members/v1/statements/home-00003": statement("home-00003", standingReady.slice(0, 2), [
    line("award-2", null, "AVAILABILITY", 192_000),
    line("award-2", EVENT, "UTILISATION", 5_735),
  ]),
  "members/v1/statements/home-09876": statement("home-09876", [...standingReady, ...earlierEnergy]),
  "copilot/v1/proposals": [
    {
      proposal_id: "proposal-2",
      event_id: EVENT,
      findings: [
        {
          text: "The frequency fell to 49.195 Hz, 2.1 s after the event began.",
          citations: [{ query_id: `/v1/evidence/${EVENT}/event`, result_sha256: "4be1".repeat(16) }],
        },
      ],
      change: { deadband_uhz: 15_000, full_at_uhz: 400_000 },
      rationale: { text: "A steeper curve would have kept the frequency higher.", citations: [] },
    },
    {
      proposal_id: "proposal-1",
      event_id: EARLIER,
      findings: [
        {
          text: "The frequency fell to 49.301 Hz, 2.0 s after the event began.",
          citations: [{ query_id: `/v1/evidence/${EARLIER}/event`, result_sha256: "77aa".repeat(16) }],
        },
      ],
    },
  ],
});

export interface Mock {
  url: string;
  answers: Record<string, unknown>;
  /** Services that do not answer, as nginx reports them. */
  away: Set<string>;
  posts: { path: string; body: unknown }[];
  /** What the next POST gets. */
  reply: { status: number; body: unknown };
  /** Sends a picture to every open stream. */
  push(at_us: number, hz: number): void;
  /** Cuts every open stream. */
  cut(): void;
  streams(): number;
  [Symbol.asyncDispose](): Promise<void>;
}

export async function serve(build: "demo" | "live"): Promise<Mock> {
  const open = new Set<ServerResponse>();
  const mock: Omit<Mock, "url"> = {
    answers: answers(),
    away: new Set(),
    posts: [],
    reply: { status: 202, body: {} },
    push(at_us, hz) {
      for (const stream of open) {
        stream.write(
          `data: ${JSON.stringify({ at_us, frequency_uhz: Math.round(hz * 1e6), homes_power_w: 0, reporting: 10_000, event: null })}\n\n`,
        );
      }
    },
    cut() {
      for (const stream of open) stream.destroy();
    },
    streams: () => open.size,
    async [Symbol.asyncDispose]() {
      server.closeAllConnections();
      await new Promise((resolve) => server.close(resolve));
    },
  };

  const server = createServer(async (request, response) => {
    const path = new URL(request.url ?? "/", "http://mock").pathname;
    const json = (status: number, body: unknown) => {
      response.writeHead(status, { ...SECURITY, "content-type": "application/json" });
      response.end(JSON.stringify(body));
    };
    if (path.startsWith("/api/")) {
      const what = path.slice("/api/".length);
      if (mock.away.has(what.split("/")[0] ?? ""))
        return json(503, { error: "the service is not available" });
      if (request.method === "POST") {
        const parts: Buffer[] = [];
        for await (const part of request) parts.push(part as Buffer);
        mock.posts.push({ path: what, body: JSON.parse(Buffer.concat(parts).toString()) });
        return json(mock.reply.status, mock.reply.body);
      }
      if (what === "pulse/v1/grid/stream") {
        response.writeHead(200, { ...SECURITY, "content-type": "text/event-stream" });
        response.write(": hello\n\n");
        open.add(response);
        response.on("close", () => open.delete(response));
        return;
      }
      const answer = mock.answers[what];
      return answer === undefined ? json(404, { error: "not found" }) : json(200, answer);
    }
    try {
      const file = path === "/" ? "/index.html" : path;
      const body = await readFile(here(`dist/${build}${file}`));
      response.writeHead(200, {
        ...SECURITY,
        "content-type": TYPES[extname(file)] ?? "application/octet-stream",
      });
      response.end(body);
    } catch {
      json(404, { error: "not found" });
    }
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  return Object.assign(mock, { url: `http://127.0.0.1:${(server.address() as AddressInfo).port}` });
}
