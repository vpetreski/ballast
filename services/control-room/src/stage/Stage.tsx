import { type ReactNode, useMemo, useRef } from "react";
import { CASES, type CaseName, cutsOf, momentAt, type Runs } from "../physics/run.ts";
import scenario from "../scenario.json" with { type: "json" };
import { count, hertz, lights, narrate, percent } from "../words.ts";
import { useTime } from "./hooks.ts";
import { LIGHTS } from "./island.ts";
import { Land } from "./Land.tsx";
import { Lights } from "./Lights.tsx";
import { darkness } from "./lights.ts";
import type { Player } from "./player.ts";

export const ISLANDS: Record<CaseName, { title: string; how: string }> = {
  A: { title: "Conventional reserve only", how: "The other power plants open up. That takes seconds." },
  B: { title: "Homes that act by themselves", how: "Each battery feels the frequency in its own socket." },
  C: {
    title: "The same homes, through the cloud",
    how: "Each reading goes to a data centre and back first.",
  },
};

const AT_REST = { hz: scenario.nominalHz, homesMw: 0, cutMw: 0 };

export function Swatch({ name }: { name: CaseName }) {
  return (
    <svg className={`swatch curve ${name}`} viewBox="0 0 28 8" aria-hidden="true">
      <path d="M0 4H28" />
    </svg>
  );
}

interface Props {
  player: Player;
  runs: Runs | null;
  children: ReactNode;
}

export function Stage({ player, runs, children }: Props) {
  const stage = useRef<HTMLDivElement>(null);
  const time = useTime(player);
  const dark = useMemo(
    () => CASES.map((name) => (runs ? darkness(cutsOf(runs[name]), scenario.demandMw) : [])),
    [runs],
  );
  const now = (name: CaseName) => (runs ? momentAt(runs[name], time) : AT_REST);

  return (
    <section className="stage" aria-labelledby="question">
      {children}
      <div className="islands" ref={stage}>
        <Lights player={player} dark={dark} stage={stage} />
        {CASES.map((name) => {
          const { hz, homesMw, cutMw } = now(name);
          const out = lights(cutMw);
          return (
            <article key={name} className="island" data-case={name} aria-labelledby={`island-${name}`}>
              <header>
                <h2 id={`island-${name}`}>
                  <b>{name}</b> {ISLANDS[name].title}
                </h2>
                <p>
                  <Swatch name={name} />
                  {ISLANDS[name].how}
                </p>
              </header>
              <div className="map" data-island={name}>
                <Land tripped={time >= 0} />
              </div>
              <dl>
                <div className="hz">
                  <dt>Frequency</dt>
                  <dd>
                    {hertz(hz)} <small>Hz</small>
                  </dd>
                </div>
                <div className="out" data-out={out > 0}>
                  <dt>Lights out</dt>
                  <dd>
                    {count(out)} <small>{out > 0 ? `= ${percent(cutMw)}` : `of ${count(LIGHTS)}`}</small>
                  </dd>
                </div>
                <div className="homes">
                  <dt>From homes</dt>
                  <dd>
                    {homesMw.toFixed(0)} <small>MW</small>
                  </dd>
                </div>
              </dl>
            </article>
          );
        })}
      </div>
    </section>
  );
}

export function Narration({ player, runs }: Pick<Props, "player" | "runs">) {
  const time = useTime(player);
  const cut = (name: CaseName) => (runs ? momentAt(runs[name], time).cutMw : 0);
  return (
    <p className="narration" aria-live="polite">
      {narrate(time, { A: cut("A"), B: cut("B"), C: cut("C") })}
    </p>
  );
}
