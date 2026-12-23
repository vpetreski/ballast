// The part of the page that exists only beside the running system.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Steps } from "../Journey.tsx";
import scenario from "../scenario.json" with { type: "json" };
import { count } from "../words.ts";
import { useService } from "./api.ts";
import { Explanation } from "./Decision.tsx";
import { Now } from "./Now.tsx";
import { Fact, Facts, Panel } from "./Panel.tsx";
import { EventStatement, HomePicker, sum } from "./Statement.tsx";
import {
  account,
  arming,
  awards,
  books,
  type Deliveries,
  deliveries,
  edgeState,
  type GridEvent,
  gridEvents,
  proposals,
  statement,
} from "./shapes.ts";
import { clock, energy, money, power, price } from "./units.ts";

const client = new QueryClient();

export default function Live() {
  return (
    <QueryClientProvider client={client}>
      <section className="journey live" id="live" aria-labelledby="live-title">
        <h2 id="live-title">The system running behind this page</h2>
        <p>
          Everything here comes from the services themselves. Make the unit fail, and follow the event from
          the order to the explanation.
        </p>
        <Story />
      </section>
    </QueryClientProvider>
  );
}

const newest = (all: GridEvent[] | undefined): GridEvent | undefined =>
  all?.reduce<GridEvent | undefined>(
    (best, one) => (best === undefined || one.opened_at_us > best.opened_at_us ? one : best),
    undefined,
  );

const tally = ({ deliveries: all }: Deliveries) => {
  const verdicts = new Map<string, number>();
  for (const { verdict } of all) verdicts.set(verdict, (verdicts.get(verdict) ?? 0) + 1);
  return [...verdicts].sort();
};

function Story() {
  const picker = useId();
  const [chosen, setChosen] = useState<string | null>(null);
  const [device, setDevice] = useState("home-00001");

  const edge = useService("edge", "state", edgeState, 500);
  const events = useService("pulse", "events", gridEvents, 2_000);
  const event = events.data?.find((e) => e.event_id === chosen) ?? newest(events.data);
  const explained = useService("copilot", "proposals", proposals, 3_000);
  // Without pulse, the copilot still knows which events it explained, the newest first.
  const eventId = event?.event_id ?? explained.data?.at(0)?.event_id ?? null;
  const judged = useService("dispatch", eventId && `events/${eventId}/deliveries`, deliveries, (data) =>
    data?.settled ? false : 3_000,
  );
  const sold = useService("market", "awards", awards, 5_000);
  // The order of an event is the one whose period it began in. The next period is sold before this one is over, so the newest
  // award may be about another time. Before the first event, "now" takes the place of its beginning.
  const at = event?.opened_at_us ?? (eventId === null ? edge.data?.scenario_us : undefined);
  const judgedFor = judged.data?.manifest?.award_id;
  const award = sold.data?.find((a) =>
    at === undefined ? a.award_id === judgedFor : a.period_start_us <= at && at < a.period_end_us,
  );
  // Without the market, dispatch still knows the award of a judged event. Before any event, the first award is a good guess.
  const awardId = award?.award_id ?? judgedFor ?? (eventId === null ? "award-1" : null);
  const armed = useService("dispatch", awardId && `awards/${awardId}`, arming, 3_000);
  const accounts = useService("ledger", "books", books, 3_000);
  // The operator pays for every event, so its account shows whether this one is paid, whichever home is chosen below.
  const operator = useService("ledger", "accounts/operator", account, 3_000);
  const paid = useService("members", `statements/${encodeURIComponent(device)}`, statement, 3_000);
  const proposal = explained.data?.find((p) => p.event_id === eventId);

  const joules = (key: "evidence_j" | "metered_j") =>
    judged.data?.deliveries.reduce((all, d) => all + d[key], 0) ?? 0;
  const heard = judged.data?.deliveries.filter((d) => d.verdict !== "ABSENT").length ?? 0;
  const spent = operator.data?.newest_entries.filter((line) => line.event_id === eventId) ?? [];
  const isPaid = spent.length > 0 || paid.data?.lines.some((line) => line.event_id === eventId) === true;

  return (
    <>
      <Now edge={edge} />
      <div className="which">
        <h3>One event, step by step</h3>
        {events.data && events.data.length > 1 && (
          <p>
            <label htmlFor={picker}>Event </label>
            <select id={picker} value={eventId ?? ""} onChange={(e) => setChosen(e.currentTarget.value)}>
              {events.data.map((e) => (
                <option key={e.event_id} value={e.event_id}>
                  {clock(e.opened_at_us)}, {e.event_id}
                </option>
              ))}
            </select>
          </p>
        )}
      </div>
      <Steps
        facts={{
          order: {
            done:
              // After its period an order is released, but an event that was judged by it had it.
              armed.data?.status === "ARMED" || judged.data?.manifest !== undefined,
            shown: (
              <>
                <Panel service="market" answer={sold}>
                  {() =>
                    award ? (
                      <Facts>
                        <Fact name="Period">
                          {clock(award.period_start_us)} to {clock(award.period_end_us)}
                        </Fact>
                        <Fact name="Sold">{power(award.awarded_w)}</Fact>
                        <Fact name="For standing ready">
                          {price(award.availability_price_micros_per_mw_h, award.currency)} per MW and hour
                        </Fact>
                        <Fact name="For energy">
                          {price(award.utilisation_price_micros_per_mwh, award.currency)} per MWh
                        </Fact>
                      </Facts>
                    ) : (
                      <p className="calm">
                        {sold.data?.length === 0 || at === undefined
                          ? "Nothing is sold yet."
                          : "Nothing was sold for this time."}
                      </p>
                    )
                  }
                </Panel>
                <Panel service="dispatch" answer={armed}>
                  {(data) => (
                    <Facts>
                      <Fact name="Homes asked">{count(data.snapshot.homes)}</Fact>
                      {data.status === "RELEASED" ? (
                        <Fact name="Now">released, the period is over</Fact>
                      ) : (
                        <Fact name="Confirmed">
                          {power(data.confirmed_w)} of {power(data.awarded_w)}
                        </Fact>
                      )}
                      {data.failed_homes > 0 && (
                        <Fact name="Homes replaced" tone="bad">
                          {count(data.failed_homes)}
                        </Fact>
                      )}
                    </Facts>
                  )}
                </Panel>
              </>
            ),
          },
          event: {
            done: event !== undefined,
            shown: (
              <Panel service="pulse" answer={events}>
                {() =>
                  event ? <Event event={event} /> : <p className="calm">No event yet. The grid is calm.</p>
                }
              </Panel>
            ),
          },
          evidence: {
            done: heard > 0,
            shown: (
              <Panel service="dispatch" answer={judged}>
                {(data) => (
                  <Facts>
                    <Fact name="Evidence and meter arrived">
                      {count(heard)} of {count(data.deliveries.length)} homes
                    </Fact>
                    <Fact name="Homes signed for">{energy(joules("evidence_j"))}</Fact>
                    <Fact name="Meters counted">{energy(joules("metered_j"))}</Fact>
                  </Facts>
                )}
              </Panel>
            ),
          },
          verdict: {
            done: judged.data?.manifest !== undefined,
            shown: (
              <Panel service="dispatch" answer={judged}>
                {(data) => (
                  <Facts>
                    {tally(data).map(([verdict, homes]) => (
                      <Fact
                        key={verdict}
                        name={verdict.toLowerCase()}
                        {...(verdict === "DELIVERED" ? {} : { tone: "bad" as const })}
                      >
                        {count(homes)} {homes === 1 ? "home" : "homes"}
                      </Fact>
                    ))}
                    {data.manifest && (
                      <>
                        <Fact name="Accepted">{energy(data.manifest.accepted_j)}</Fact>
                        <Fact name="Fingerprint of the list">
                          {data.manifest.deliveries_sha256.slice(0, 12)}
                        </Fact>
                      </>
                    )}
                  </Facts>
                )}
              </Panel>
            ),
          },
          payment: {
            done: isPaid,
            shown: (
              <>
                <Panel service="ledger" answer={accounts}>
                  {(data) => (
                    <Facts>
                      <Fact name="Paid by the operator for this event">
                        {!operator.data
                          ? "not known"
                          : spent[0]
                            ? money(-sum(spent), spent[0].currency)
                            : "nothing yet"}
                      </Fact>
                      <Fact name="Lines in the books, all events">{count(data.postings)}</Fact>
                      <Fact
                        name="All lines add up to"
                        {...(data.sum_micros === 0 ? {} : { tone: "bad" as const })}
                      >
                        {count(data.sum_micros)}
                      </Fact>
                    </Facts>
                  )}
                </Panel>
                <Panel service="members" answer={paid}>
                  {(data) => <EventStatement statement={data} eventId={eventId} awardId={awardId} />}
                </Panel>
                <HomePicker homes={edge.data?.homes ?? scenario.homes} onPick={setDevice} />
              </>
            ),
          },
          explanation: {
            done: proposal !== undefined,
            shown: (
              <Panel service="copilot" answer={explained}>
                {() =>
                  proposal ? (
                    <Explanation key={proposal.proposal_id} proposal={proposal} />
                  ) : (
                    <p className="calm">No explanation of this event yet.</p>
                  )
                }
              </Panel>
            ),
          },
        }}
      />
    </>
  );
}

function Event({ event }: { event: GridEvent }) {
  return (
    <Facts>
      <Fact name="Name">{event.event_id}</Fact>
      <Fact name="Began at">{clock(event.opened_at_us)}</Fact>
      <Fact name="Lowest frequency">{(event.nadir_uhz / 1e6).toFixed(3)} Hz</Fact>
      {event.rocof_uhz_per_s != null && (
        <Fact name="Steepest fall">{(Math.abs(event.rocof_uhz_per_s) / 1e6).toFixed(2)} Hz per second</Fact>
      )}
      <Fact name="Lasted">
        {event.closed_at_us == null
          ? "still going on"
          : `${((event.closed_at_us - event.opened_at_us) / 1e6).toFixed(0)} s`}
      </Fact>
    </Facts>
  );
}
