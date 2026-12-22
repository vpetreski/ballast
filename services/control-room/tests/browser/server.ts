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

export const EVENT = "a3f09b1c22d4e5f6";
const US = 1_000_000;
const award = {
  award_id: "award-1",
  period_start_us: 0,
  period_end_us: 14_400 * US,
  awarded_w: 40_000_000,
  availability_price_micros_per_mw_h: 12_000_000,
  utilisation_price_micros_per_mwh: 180_000_000,
  currency: "ISL",
};
const home = (n: number, verdict: string) => ({
  device_id: `home-${String(n).padStart(5, "0")}`,
  verdict,
  owed_j: 114_700,
  evidence_j: verdict === "DISPUTED" ? 172_000 : 114_700,
  metered_j: 114_700,
  accepted_j: verdict === "DISPUTED" ? 0 : 114_700,
});

/** What each service answers, by service and path. A test may change it at any time. */
export const answers = (): Record<string, unknown> => ({
  "edge/v1/state": {
    homes: 10_000,
    armed: 10_000,
    frequency_uhz: 50_000_000,
    homes_w: 0,
    customers_cut_w: 0,
    scenario_us: 412 * US,
    clock: { wall_us: 1, scenario_us: 0, speed_milli: 1000, revision: 1 },
    trip: { case: "B", began_us: 100 * US, recorded_until_us: 250 * US },
    faults: { lying_device: null, clock_skew_device: null, wrong_curve_share: 0 },
    gateway: { streams: 100, unconfirmed: 0, readings_sent: 1, readings_dropped: 0 },
    physics: { behind_us: 0, step_ns: 29_000 },
  },
  "pulse/v1/events": [
    {
      event_id: EVENT,
      phase: "CLOSED",
      opened_at_us: 105_200_000,
      closed_at_us: 186_000_000,
      nadir_uhz: 49_194_874,
      nadir_at_us: 107_300_000,
      rocof_uhz_per_s: -1_190_000,
    },
  ],
  "market/v1/awards": [award],
  "dispatch/v1/awards/award-1": {
    ...award,
    status: "ARMED",
    snapshot: { homes: 10_000, target_w: 40_000_000, ceiling_w: 42_000_000 },
    curve: { deadband_uhz: 15_000, full_at_uhz: 500_000 },
    asked_w: 40_000_000,
    confirmed_w: 40_000_000,
    committed_w: 40_000_000,
    failed_homes: 3,
  },
  [`dispatch/v1/events/${EVENT}/deliveries`]: {
    event_id: EVENT,
    settled: true,
    manifest: {
      award_id: "award-1",
      deliveries: 10_000,
      accepted_j: 1_146_885_300,
      deliveries_sha256: "9f2c7a10".repeat(8),
    },
    deliveries: Array.from({ length: 10_000 }, (_, n) => home(n + 1, n === 2 ? "DISPUTED" : "DELIVERED")),
  },
  "ledger/v1/books": {
    postings: 40_004,
    sum_micros: 0,
    unbalanced_entries: 0,
    settled_events: 1,
    waiting_events: 0,
    parked_events: [],
    rejected_messages: 0,
    unpublished_postings: 0,
  },
  "members/v1/statements/home-00001": {
    device_id: "home-00001",
    currency: "ISL",
    total_micros: 177_961,
    lines: [
      { event_id: "", kind: "AVAILABILITY", amount_micros: 192_000 },
      { event_id: "", kind: "FEE", amount_micros: -19_200 },
      { event_id: EVENT, kind: "UTILISATION", amount_micros: 5_735 },
      { event_id: EVENT, kind: "FEE", amount_micros: -574 },
    ],
  },
  "copilot/v1/proposals": [
    {
      proposal_id: "proposal-1",
      event_id: EVENT,
      findings: [
        {
          text: "The frequency fell to 49.195 Hz, 2.3 seconds after the trip, and no customers were cut.",
          citations: [{ query_id: "grid-frequency/105200000-186000000", result_sha256: "4be1".repeat(16) }],
        },
      ],
      change: { deadband_uhz: 15_000, full_at_uhz: 400_000 },
      rationale: { text: "A steeper curve would have kept the frequency higher.", citations: [] },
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
