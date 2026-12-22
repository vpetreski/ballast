// Every pair of round trip and inertia, tried with the same physics as above. Lit means that no light goes out on C.
import { type PointerEvent, useEffect, useMemo, useRef, useState } from "react";
import type { Settings } from "../physics/run.ts";
import {
  type Answer,
  COLUMNS,
  INERTIA,
  inertiaWhereCloudAlwaysWorks,
  longestGoodRoundTrip,
  type Question,
  ROUND_TRIP,
  ROWS,
  rowOf,
} from "../physics/sweep.ts";
import scenario from "../scenario.json" with { type: "json" };
import { boundary, percent } from "../words.ts";
import { useSize } from "./hooks.ts";

/** One lamp per computed cell, as bright as island C is with those settings. */
function drawLamps(canvas: HTMLCanvasElement, { cells }: Answer, width: number, height: number) {
  const density = Math.min(window.devicePixelRatio, 3);
  canvas.width = Math.round(width * density);
  canvas.height = Math.round(height * density);
  const context = canvas.getContext("2d");
  if (!context) return;
  const [wide, high] = [canvas.width / COLUMNS, canvas.height / ROWS];
  const lamp = Math.min(wide, high);
  for (const [n, cutMw] of cells.entries()) {
    const x = ((n % COLUMNS) + 0.5) * wide;
    // High inertia belongs at the top.
    const y = (ROWS - Math.floor(n / COLUMNS) - 0.5) * high;
    const share = cutMw / scenario.demandMw;
    context.fillStyle =
      cutMw === 0 ? "#ffc56b" : share < 0.08 ? "#7d6a4b" : share < 0.15 ? "#4b4d4f" : "#2b3a46";
    context.beginPath();
    context.arc(x, y, lamp * (cutMw === 0 ? 0.3 : 0.2), 0, 2 * Math.PI);
    context.fill();
  }
}

function useSweep(homesMw: number): Answer | null {
  const [answer, setAnswer] = useState<Answer | null>(null);
  const worker = useRef<Worker | null>(null);
  useEffect(() => {
    const made = new Worker(new URL("../physics/sweep.worker.ts", import.meta.url), { type: "module" });
    made.onmessage = ({ data }: MessageEvent<Answer>) => setAnswer(data);
    worker.current = made;
    return () => made.terminate();
  }, []);
  useEffect(() => {
    worker.current?.postMessage({ homesMw } satisfies Question);
  }, [homesMw]);
  return answer;
}

/** The middle of the cells that share a result, to write the result there. Small areas get no label. */
function labels({ cells }: Answer, height: number) {
  const areas = new Map<number, { cells: number; column: number; row: number }>();
  for (const [n, cutMw] of cells.entries()) {
    const area = areas.get(cutMw) ?? { cells: 0, column: 0, row: 0 };
    area.cells += 1;
    area.column += n % COLUMNS;
    area.row += Math.floor(n / COLUMNS);
    areas.set(cutMw, area);
  }
  const written: { cutMw: number; column: number; row: number }[] = [];
  const large = [...areas]
    .filter(([, area]) => area.cells > cells.length * 0.07)
    .sort(([, a], [, b]) => b.cells - a.cells);
  for (const [cutMw, area] of large) {
    const label = { cutMw, column: area.column / area.cells, row: area.row / area.cells };
    // On a small screen the larger area wins.
    const apart = written.every((other) => (Math.abs(other.row - label.row) / ROWS) * height > 26);
    if (apart) written.push(label);
  }
  return written;
}

interface Props {
  settings: Settings;
  onChange: (settings: Settings) => void;
}

export function Boundary({ settings, onChange }: Props) {
  const answer = useSweep(settings.homesMw);
  const canvas = useRef<HTMLCanvasElement>(null);
  const { width, height } = useSize(canvas);
  // A coarse map already shows the shape, but a neighbour's result is not good enough for a sentence with a number in it.
  const exact = answer?.exact && answer.homesMw === settings.homesMw ? answer.cells : null;
  const always = useMemo(() => exact && inertiaWhereCloudAlwaysWorks(exact), [exact]);

  useEffect(() => {
    if (canvas.current && answer && width > 0) drawLamps(canvas.current, answer, width, height);
  }, [answer, width, height]);

  const pick = (event: PointerEvent<HTMLElement>) => {
    if (event.buttons !== 1) return;
    const box = event.currentTarget.getBoundingClientRect();
    const across = Math.min(Math.max((event.clientX - box.left) / box.width, 0), 1);
    const up = Math.min(Math.max((box.bottom - event.clientY) / box.height, 0), 1);
    onChange({
      ...settings,
      roundTripS: Math.round(across * ROUND_TRIP.max * 20) / 20,
      inertiaS: Math.round((INERTIA.min + up * (INERTIA.max - INERTIA.min)) * 10) / 10,
    });
  };

  const across = (settings.roundTripS / ROUND_TRIP.max) * 100;
  const down = (1 - (settings.inertiaS - INERTIA.min) / (INERTIA.max - INERTIA.min)) * 100;
  const sentence =
    exact && boundary(settings.inertiaS, longestGoodRoundTrip(exact, rowOf(settings.inertiaS)), always);

  return (
    <section className="boundary" aria-labelledby="boundary">
      <div>
        <h2 id="boundary">Where the cloud is good enough</h2>
        <p>
          The map tries every cloud round trip and every inertia with {settings.homesMw} MW from the homes.
          Where it is lit, island C keeps all its lights.
        </p>
        <p aria-live="polite">{sentence ?? "Computing the map."}</p>
        {exact && (
          <p>
            {always !== null
              ? `From ${always.toFixed(1)} s of inertia up, the round trip no longer matters here. A big, heavy grid gives the cloud time. The usual island, with ${scenario.inertiaS.toFixed(1)} s, does not.`
              : "More inertia helps, but with this much power from the homes no row of the map is lit from end to end."}
          </p>
        )}
        <p className="aside">
          Choose a point on the map, or use the controls above. The usual round trip of {scenario.roundTripS}{" "}
          s is our assumption, not a measurement.
        </p>
      </div>
      <figure className="field">
        <div className="up" aria-hidden="true">
          <span>{INERTIA.min} s</span>
          <span>Inertia</span>
          <span>{INERTIA.max} s</span>
        </div>
        <div
          className="paper"
          role="img"
          aria-label={`Map of round trip against inertia. ${sentence ?? ""}`}
          data-exact={exact !== null}
          onPointerDown={(event) => {
            event.currentTarget.setPointerCapture(event.pointerId);
            pick(event);
          }}
          onPointerMove={pick}
        >
          <canvas ref={canvas} />
          <svg aria-hidden="true">
            {answer &&
              labels(answer, height).map(({ cutMw, column, row }) => (
                <text
                  key={cutMw}
                  x={`${((column + 0.5) / COLUMNS) * 100}%`}
                  y={`${(1 - (row + 0.5) / ROWS) * 100}%`}
                  textAnchor="middle"
                >
                  {cutMw === 0 ? "all lights stay on" : `${percent(cutMw)} cut`}
                </text>
              ))}
            <circle className="here under" cx={`${across}%`} cy={`${down}%`} r="10" />
            <circle className="here" cx={`${across}%`} cy={`${down}%`} r="10" />
          </svg>
        </div>
        <div className="right" aria-hidden="true">
          <span>{ROUND_TRIP.min} s</span>
          <span>Cloud round trip</span>
          <span>{ROUND_TRIP.max} s</span>
        </div>
      </figure>
    </section>
  );
}
