// What this page believes about the services. Every answer passes through here before a component sees it: unknown fields
// are dropped, and a missing or odd one makes the answer "unreadable" instead of breaking the page later.
import { z } from "zod";

/** Protobuf's own JSON writes 64-bit integers as text. Both forms are fine. */
const integer = z
  .union([
    z.number(),
    z
      .string()
      .regex(/^-?\d+$/)
      .transform(Number),
  ])
  .pipe(z.number().int());
/** "DELIVERY_VERDICT_SHORT" and "SHORT" say the same. */
const ending = (prefix: string) => z.string().transform((text) => text.replace(prefix, ""));

export const picture = z.object({ at_us: integer, frequency_uhz: integer });
export type Picture = z.infer<typeof picture>;

export const edgeState = z.object({
  homes: integer,
  armed: integer,
  frequency_uhz: integer,
  homes_w: integer,
  customers_cut_w: integer,
  scenario_us: integer,
  trip: z.object({ case: z.enum(["A", "B", "C"]), began_us: integer }).nullable(),
  gateway: z.object({ streams: integer, unconfirmed: integer }),
});
export type EdgeState = z.infer<typeof edgeState>;

export const gridEvents = z.array(
  z.object({
    event_id: z.string(),
    opened_at_us: integer,
    closed_at_us: integer.nullish(),
    nadir_uhz: integer,
    nadir_at_us: integer,
    rocof_uhz_per_s: integer.nullish(),
  }),
);
export type GridEvent = z.infer<typeof gridEvents>[number];

const award = z.object({
  award_id: z.string(),
  period_start_us: integer,
  period_end_us: integer,
  awarded_w: integer,
  availability_price_micros_per_mw_h: integer,
  utilisation_price_micros_per_mwh: integer,
  currency: z.string(),
});
export const awards = z.array(award);
export type Award = z.infer<typeof award>;

export const arming = z.object({
  status: z.string(),
  awarded_w: integer,
  confirmed_w: integer,
  snapshot: z.object({ homes: integer }),
  failed_homes: integer,
});

export const deliveries = z.object({
  settled: z.boolean(),
  manifest: z
    .object({ award_id: z.string(), deliveries: integer, accepted_j: integer, deliveries_sha256: z.string() })
    .optional(),
  deliveries: z.array(
    z.object({
      device_id: z.string(),
      verdict: ending("DELIVERY_VERDICT_"),
      evidence_j: integer,
      metered_j: integer,
      accepted_j: integer,
    }),
  ),
});
export type Deliveries = z.infer<typeof deliveries>;

export const books = z.object({
  postings: integer,
  sum_micros: integer,
  unbalanced_entries: integer,
  settled_events: integer.optional(),
});

/** A line without an event is about standing ready for the whole period of its award. */
const line = z.object({
  award_id: z.string().nullish(),
  event_id: z.string().nullish(),
  kind: ending("POSTING_KIND_").nullish(),
  amount_micros: integer,
});
const lines = z.array(line);
export type Line = z.infer<typeof line>;
export const account = z.object({ newest_entries: z.array(line.extend({ currency: z.string() })) });
export const statement = z.object({
  device_id: z.string(),
  currency: z.string(),
  lines,
  /** Money that waits until the evidence and the meter of the home agree. */
  held: z
    .object({ lines })
    .default({ lines: [] })
    .transform((held) => held.lines),
});
export type Statement = z.infer<typeof statement>;

const citation = z.object({ query_id: z.string(), result_sha256: z.string() });
const claim = z.object({ text: z.string(), citations: z.array(citation).default([]) });
export const proposals = z.array(
  z.object({
    proposal_id: z.string(),
    event_id: z.string(),
    findings: z.array(claim).default([]),
    change: z.object({ deadband_uhz: integer, full_at_uhz: integer }).nullish(),
    rationale: claim.nullish(),
    decision: z
      .object({ outcome: ending("DECISION_OUTCOME_"), operator_id: z.string().optional() })
      .nullish(),
  }),
);
export type Proposal = z.infer<typeof proposals>[number];
