// The running system at this moment, and the button that makes something happen.
import { useMemo, useRef, useState } from "react";
import { CASES, type CaseName } from "../physics/run.ts";
import scenario from "../scenario.json" with { type: "json" };
import { LIGHTS, lightsOut } from "../stage/island.ts";
import { Land } from "../stage/Land.tsx";
import { Lights } from "../stage/Lights.tsx";
import { ISLANDS } from "../stage/Stage.tsx";
import { count, hertz } from "../words.ts";
import { type Answered, send } from "./api.ts";
import { LiveTrace } from "./LiveTrace.tsx";
import { Fact, Facts, Panel } from "./Panel.tsx";
import type { EdgeState } from "./shapes.ts";
import { useGridStream } from "./stream.ts";
import { clock, power } from "./units.ts";

/** One run of edge: five seconds of rest, the trip, and the way back. */
const RUN_US = 150_000_000;
const TRIP_AFTER_US = 5_000_000;

const LINK = {
  connecting: "Connecting to pulse.",
  live: "Live from pulse.",
  quiet: "Pulse is connected, but sends nothing new.",
  interrupted: "The live line is interrupted. Trying again.",
} as const;

/** Here nothing is replayed: the lights show the newest state, whatever the time is. */
const STILL = { time: 0, subscribe: () => () => {} };

export function Now({ edge }: { edge: Answered<EdgeState> }) {
  const stage = useRef<HTMLDivElement>(null);
  const { link, history } = useGridStream();
  const state = edge.data;
  const out = state ? lightsOut(state.customers_cut_w / 1e6, scenario.demandMw) : 0;
  const dark = useMemo(() => [[{ at: -1e6, below: out }]], [out]);
  const since = state?.trip ? state.scenario_us - state.trip.began_us : null;
  const running = since !== null && since < RUN_US;
  // The last picture of a silent stream is not the frequency of this moment. Edge knows it too, while edge answers.
  const hz = history.at(-1)?.frequency_uhz ?? (edge.error ? undefined : state?.frequency_uhz);

  return (
    <div className="now-grid">
      <div className="running" ref={stage}>
        <Lights player={STILL} dark={dark} stage={stage} />
        <div className="map" data-island="live">
          <Land tripped={running && since >= TRIP_AFTER_US} />
        </div>
      </div>
      <div className="line">
        <p className="link" data-link={link} role="status">
          {LINK[link]}
        </p>
        <LiveTrace history={history} />
      </div>
      <div className="state">
        {hz !== undefined && (
          <Facts>
            <Fact name="Frequency">{hertz(hz / 1e6)} Hz</Fact>
          </Facts>
        )}
        <Panel service="edge" answer={edge}>
          {(now) => (
            <>
              <Facts>
                <Fact name="Lights out" {...(out > 0 ? { tone: "bad" as const } : {})}>
                  {count(out)} of {count(LIGHTS)}
                </Fact>
                <Fact name="Homes armed">
                  {count(now.armed)} of {count(now.homes)}
                </Fact>
                <Fact name="From homes">{power(now.homes_w)}</Fact>
                <Fact name="Island time">{clock(now.scenario_us)}</Fact>
              </Facts>
              <Trip
                run={running ? "on" : since === null ? "none" : "over"}
                left={since === null ? 0 : Math.ceil((RUN_US - since) / 1e6)}
              />
            </>
          )}
        </Panel>
      </div>
    </div>
  );
}

function Trip({ run, left }: { run: "none" | "on" | "over"; left: number }) {
  const [name, setName] = useState<CaseName>("B");
  const [problem, setProblem] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const trip = async () => {
    setSending(true);
    setProblem(await send("edge", "trips", { case: name, speed: 1 }));
    setSending(false);
  };
  return (
    <form
      className="trip-form"
      onSubmit={(event) => {
        event.preventDefault();
        void trip();
      }}
    >
      <fieldset disabled={run === "on" || sending}>
        <legend>Make the largest unit fail</legend>
        {CASES.map((choice) => (
          <label key={choice}>
            <input type="radio" name="case" checked={name === choice} onChange={() => setName(choice)} />
            <span>
              <b>{choice}</b> {ISLANDS[choice].title}
            </span>
          </label>
        ))}
        <button type="submit">Trip the unit</button>
      </fieldset>
      {/* A screen reader reads every change of a status aloud, so the seconds stand beside it. */}
      <p>
        <span role="status">
          {run === "on" ? "A run is going on." : (problem ?? (run === "over" ? "The last run is over." : ""))}
        </span>
        {run === "on" && ` It ends in ${left} s of island time.`}
      </p>
    </form>
  );
}
