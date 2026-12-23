import { useRef } from "react";
import scenario from "../scenario.json" with { type: "json" };
import { useSize } from "../stage/hooks.ts";
import { RANGE_HZ } from "../stage/Trace.tsx";
import { type History, WINDOW_US } from "./stream.ts";

/** The last minute of the running grid. */
export function LiveTrace({ history }: { history: History }) {
  const box = useRef<HTMLDivElement>(null);
  const { width, height } = useSize(box);
  const newest = history.findLast((p) => p !== null);
  const end = newest?.at_us ?? 0;
  const live = history.at(-1) !== null;
  const x = (at_us: number) => width - ((end - at_us) / WINDOW_US) * width;
  const y = (hz: number) => ((RANGE_HZ.high - hz) / (RANGE_HZ.high - RANGE_HZ.low)) * height;

  let pen = "M";
  let path = "";
  for (const p of history) {
    if (p === null) pen = "M";
    else {
      path += `${pen}${x(p.at_us).toFixed(1)} ${y(p.frequency_uhz / 1e6).toFixed(1)}`;
      pen = "L";
    }
  }
  return (
    <div className="trace" ref={box}>
      <svg width={width} height={height} aria-hidden="true">
        {[48, 49, 50, 51, 52].map((hz) => (
          <g key={hz} className={hz === scenario.nominalHz ? "rule nominal" : "rule"}>
            <line x1="0" x2={width} y1={y(hz)} y2={y(hz)} />
            <text x="0" y={y(hz) - 5}>
              {hz} Hz
            </text>
          </g>
        ))}
        <g className="rule limit">
          <line x1="0" x2={width} y1={y(scenario.firstCutHz)} y2={y(scenario.firstCutHz)} />
        </g>
        <g className="rule">
          <text x="0" y={height + 17}>
            {live ? "a minute ago" : "a minute before"}
          </text>
          <text x={width} y={height + 17} textAnchor="end">
            {live ? "now" : "last heard"}
          </text>
        </g>
        <path className="now" d={path} />
        {newest && live && (
          <circle className="now" cx={x(newest.at_us)} cy={y(newest.frequency_uhz / 1e6)} r="4.5" />
        )}
      </svg>
    </div>
  );
}
