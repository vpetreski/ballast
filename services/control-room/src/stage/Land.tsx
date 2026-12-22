import scenario from "../scenario.json" with { type: "json" };
import { ASPECT, coastline, POWER_STATION } from "./island.ts";

const WIDTH = 1000;
const HEIGHT = WIDTH / ASPECT;
const COAST = `M${coastline
  .map(([x, y]) => `${(x * WIDTH).toFixed(1)} ${(y * HEIGHT).toFixed(1)}`)
  .join("L")}Z`;

/** The dark shape under the lights, and the power station that is about to fail. */
export function Land({ tripped }: { tripped: boolean }) {
  const [x, y] = [POWER_STATION[0] * WIDTH, POWER_STATION[1] * HEIGHT];
  return (
    <svg className="land" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true" data-tripped={tripped}>
      <path className="shore" d={COAST} />
      <path className="ground" d={COAST} />
      <g transform={`translate(${x} ${y})`} className="station">
        <rect x="-13" y="-13" width="26" height="26" />
        {tripped && <path d="M-26 -26L26 26M26 -26L-26 26" />}
        <text y="-58" textAnchor="middle">
          {scenario.lostMw} MW {tripped ? "lost" : "unit"}
        </text>
      </g>
    </svg>
  );
}
