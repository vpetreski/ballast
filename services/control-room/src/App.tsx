import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import init from "../vendor/island/island_wasm.js";
import { Journey } from "./Journey.tsx";
import { ARTICLE, REPOSITORY } from "./links.ts";
import { Notes } from "./Notes.tsx";
import { END_S, outcomeOf, type Settings, START_S, simulateAll } from "./physics/run.ts";
import scenario from "./scenario.json" with { type: "json" };
import { Boundary } from "./stage/Boundary.tsx";
import { Controls, USUAL } from "./stage/Controls.tsx";
import { LIGHTS } from "./stage/island.ts";
import { Player } from "./stage/player.ts";
import { Results } from "./stage/Results.tsx";
import { Narration, Stage } from "./stage/Stage.tsx";
import { Trace } from "./stage/Trace.tsx";
import { Scrubber, Transport } from "./stage/Transport.tsx";
import { verdict } from "./words.ts";

/** The demo build does not contain the live part at all. */
const Live = __LIVE__ ? lazy(() => import("./live/Live.tsx")) : null;

const LIGHT_KW = (scenario.demandMw * 1000) / LIGHTS;

export function App() {
  const [player] = useState(() => new Player({ start: START_S, end: END_S }, 1 / 5));
  const [physics, setPhysics] = useState<"loading" | "ready" | "failed">("loading");
  const [settings, setSettings] = useState<Settings>(USUAL);
  const runs = useMemo(() => (physics === "ready" ? simulateAll(settings) : null), [physics, settings]);
  const outcomes = useMemo(
    () => runs && { A: outcomeOf(runs.A), B: outcomeOf(runs.B), C: outcomeOf(runs.C) },
    [runs],
  );

  useEffect(() => {
    init().then(
      () => {
        setPhysics("ready");
        // Loading takes a while on a slow line. Whoever moved the controls meanwhile keeps the moment they chose.
        if (player.time !== START_S) return;
        // Someone who asked for less motion gets the result, and can still play it.
        if (matchMedia("(prefers-reduced-motion: reduce)").matches) player.seek(END_S);
        else player.play();
      },
      () => setPhysics("failed"),
    );
    return () => player.pause();
  }, [player]);

  const change = (next: Settings) => {
    setSettings(next);
    // A new island is judged by how it ends.
    player.pause();
    player.seek(END_S);
  };

  return (
    <>
      <header className="top">
        <strong>Ballast</strong>
        <p>Simulation of a fictional island</p>
        <nav aria-label="Project">
          {__LIVE__ && (
            <a href="#live">
              Live<span className="roomy"> system</span>
            </a>
          )}
          <a href={ARTICLE}>Article</a>
          <a href={REPOSITORY}>
            Code<span className="roomy"> on GitHub</span>
          </a>
        </nav>
      </header>
      <main>
        <Stage player={player} runs={runs}>
          <div className="intro">
            <h1 id="question">The same power station fails on three copies of one island</h1>
            <p>
              Frequency is the grid's heartbeat: 50 Hz, fifty beats per second, while supply equals demand.
              When supply is missing, it falls. Each light is {LIGHT_KW} kW, one{" "}
              <span className="whole">ten-thousandth</span> of the island's demand.
            </p>
          </div>
        </Stage>
        {physics === "failed" && (
          <p className="failed" role="alert">
            Your browser could not start the physics, a WebAssembly module, so the lights stay on. The code
            and the results are on GitHub.
          </p>
        )}
        <section className="bench" aria-label="Replay and controls">
          <div className="plot">
            <h2 className="unseen">Frequency of the three islands</h2>
            <Narration player={player} runs={runs} />
            <Trace player={player} runs={runs} outcomes={outcomes} />
            <Scrubber player={player} />
            <Transport player={player} />
            {outcomes && <Results outcomes={outcomes} />}
          </div>
          <div className="desk">
            <h2>Take control</h2>
            <Controls settings={settings} onChange={change} />
            {outcomes && <p className="verdict">{verdict(outcomes, settings.homesMw)}</p>}
          </div>
        </section>
        {/* Asks for the same module again, so it waits until the page knows that there is one. */}
        {physics === "ready" && <Boundary settings={settings} onChange={change} />}
        {Live ? (
          <Suspense fallback={null}>
            <Live />
          </Suspense>
        ) : (
          <Journey />
        )}
        <Notes />
      </main>
    </>
  );
}
