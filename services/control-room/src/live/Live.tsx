// The part of the page that exists only beside the running system.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Steps } from "../Journey.tsx";
import { count } from "../words.ts";
import { useService } from "./api.ts";
import { Explanation } from "./Decision.tsx";
import { Now } from "./Now.tsx";
import { Fact, Facts, Panel } from "./Panel.tsx";
import {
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

/** Services list things in the order that suits them. The newest is the one with the latest time in it. */
const newest = <T,>(all: T[] | undefined, time: (one: T) => number): T | undefined =>
  all?.reduce<T | undefined>(
    (best, one) => (best === undefined || time(one) > time(best) ? one : best),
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
  const event = events.data?.find((e) => e.event_id === chosen) ?? newest(events.data, (e) => e.opened_at_us);
  const explained = useService("copilot", "proposals", proposals, 3_000);
  // Without pulse, the copilot still knows which event it explained.
  const eventId = event?.event_id ?? explained.data?.at(-1)?.event_id ?? null;
  const judged = useService("dispatch", eventId && `events/${eventId}/deliveries`, deliveries, (data) =>
    data?.settled ? false : 3_000,
  );
  const sold = useService("market", "awards", awards, 5_000);
  const awardId = judged.data?.manifest?.award_id;
  const award = sold.data?.find((a) => a.award_id === awardId) ?? newest(sold.data, (a) => a.period_start_us);
  // The stand-in market has no door. Dispatch knows the award of a judged event; before one, only the stand-in's own award-1 can be asked for.
  const armed = useService("dispatch", `awards/${award?.award_id ?? awardId ?? "award-1"}`, arming, 3_000);
  const accounts = useService("ledger", "books", books, 3_000);
  const paid = useService("members", `statements/${encodeURIComponent(device)}`, statement, 3_000);
  const proposal = explained.data?.find((p) => p.event_id === eventId);

  const sum = (key: "evidence_j" | "metered_j") =>
    judged.data?.deliveries.reduce((all, d) => all + d[key], 0) ?? 0;
  const homes = judged.data?.deliveries.map((d) => d.device_id) ?? [device];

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
            done: armed.data?.status === "ARMED",
            shown: (
              <>
                <Panel service="market" answer={sold}>
                  {() =>
                    award ? (
                      <Facts>
                        <Fact name="Sold">{power(award.awarded_w)}</Fact>
                        <Fact name="For standing ready">
                          {price(award.availability_price_micros_per_mw_h, award.currency)} per MW and hour
                        </Fact>
                        <Fact name="For energy">
                          {price(award.utilisation_price_micros_per_mwh, award.currency)} per MWh
                        </Fact>
                      </Facts>
                    ) : (
                      <p className="calm">Nothing is sold yet.</p>
                    )
                  }
                </Panel>
                <Panel service="dispatch" answer={armed}>
                  {(data) => (
                    <Facts>
                      <Fact name="Homes asked">{count(data.snapshot.homes)}</Fact>
                      <Fact name="Confirmed">
                        {power(data.confirmed_w)} of {power(data.awarded_w)}
                      </Fact>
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
            done: (judged.data?.deliveries.length ?? 0) > 0,
            shown: (
              <Panel service="dispatch" answer={judged}>
                {(data) => (
                  <Facts>
                    <Fact name="Homes heard">{count(data.deliveries.length)}</Fact>
                    <Fact name="Homes signed for">{energy(sum("evidence_j"))}</Fact>
                    <Fact name="Meters counted">{energy(sum("metered_j"))}</Fact>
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
            done: (accounts.data?.postings ?? 0) > 0,
            shown: (
              <>
                <Panel service="ledger" answer={accounts}>
                  {(data) => (
                    <Facts>
                      <Fact name="Lines in the books">{count(data.postings)}</Fact>
                      <Fact
                        name="They add up to"
                        {...(data.sum_micros === 0 ? {} : { tone: "bad" as const })}
                      >
                        {count(data.sum_micros)}
                      </Fact>
                    </Facts>
                  )}
                </Panel>
                <Panel service="members" answer={paid}>
                  {(data) => (
                    <table className="results statement">
                      <caption>Statement of {data.device_id}</caption>
                      <tbody>
                        {data.lines.map((line, n) => (
                          // biome-ignore lint/suspicious/noArrayIndexKey: a statement only ever grows at its end
                          <tr key={n}>
                            <th scope="row">{(line.kind ?? "entry").toLowerCase()}</th>
                            <td>{money(line.amount_micros, data.currency)}</td>
                          </tr>
                        ))}
                      </tbody>
                      <tfoot>
                        <tr>
                          <th scope="row">{data.device_id} in all</th>
                          <td>{money(data.total_micros, data.currency)}</td>
                        </tr>
                      </tfoot>
                    </table>
                  )}
                </Panel>
                {homes.length > 1 && (
                  <p>
                    <label htmlFor={`${picker}home`}>Statement of </label>
                    <select
                      id={`${picker}home`}
                      value={device}
                      onChange={(e) => setDevice(e.currentTarget.value)}
                    >
                      {homes.slice(0, 200).map((home) => (
                        <option key={home}>{home}</option>
                      ))}
                    </select>
                  </p>
                )}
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
