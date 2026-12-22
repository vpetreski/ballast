// The frequency of the three islands over time. The lines are fixed once a run is known; playing only moves a clip.
import { useEffect, useId, useMemo, useRef } from "react";
import {
  CASES,
  cutsOf,
  END_S,
  momentAt,
  type Outcome,
  type Run,
  type Runs,
  START_S,
} from "../physics/run.ts";
import scenario from "../scenario.json" with { type: "json" };
import { useSize } from "./hooks.ts";
import type { Player } from "./player.ts";

/** Fixed, so that moving a control moves the line and not the ruler. */
export const RANGE_HZ = { low: 47.8, high: 52.2 } as const;

const TICKS_HZ = [48, 49, 50, 51, 52];

function line(run: Run, x: (at: number) => number, y: (hz: number) => number): string {
  const points: string[] = [];
  const add = (at: number, hz: number) => points.push(`${x(at).toFixed(1)} ${y(hz).toFixed(1)}`);
  add(START_S, momentAt(run, START_S).hz);
  for (const [n, hz] of run.hz.entries()) {
    const at = run.firstAt + n / run.perSecond;
    if (at > START_S && at <= END_S) add(at, hz);
  }
  return `M${points.join("L")}`;
}

const SECONDS = Array.from({ length: END_S + 1 }, (_, at) => at);

interface Props {
  player: Player;
  runs: Runs | null;
  outcomes: Record<"A" | "B" | "C", Outcome> | null;
}

export function Trace({ player, runs, outcomes }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const { width, height } = useSize(box);
  const id = useId();
  const [shown, known, head] = [
    useRef<SVGRectElement>(null),
    useRef<SVGRectElement>(null),
    useRef<SVGGElement>(null),
  ];

  const { x, y } = useMemo(
    () => ({
      x: (at: number) => ((at - START_S) / (END_S - START_S)) * width,
      y: (hz: number) => ((RANGE_HZ.high - hz) / (RANGE_HZ.high - RANGE_HZ.low)) * height,
    }),
    [width, height],
  );
  const drawn = useMemo(
    () =>
      runs &&
      CASES.map((name) => ({
        name,
        path: line(runs[name], x, y),
        cuts: cutsOf(runs[name]).map(({ at }) => ({ at, x: x(at), y: y(momentAt(runs[name], at).hz) + 5 })),
      })),
    [runs, x, y],
  );

  useEffect(() => {
    const follow = () => {
      shown.current?.setAttribute("width", String(Math.max(x(player.time), 0)));
      known.current?.setAttribute("width", String(Math.max(x(player.seen), 0)));
      head.current?.setAttribute("transform", `translate(${x(player.time)} 0)`);
      if (!runs) return;
      const marks = CASES.map((name) => ({ name, at: y(momentAt(runs[name], player.time).hz) }));
      // Letters that would cover each other are pushed apart, from the top down.
      let free = 0;
      for (const { name, at } of marks.sort((a, b) => a.at - b.at)) {
        const mark = head.current?.querySelector(`.${name}`);
        mark?.querySelector("circle")?.setAttribute("cy", String(at));
        mark?.querySelector("text")?.setAttribute("y", String(Math.max(at, free) + 5));
        free = Math.max(at, free) + 15;
      }
    };
    follow();
    return player.subscribe(follow);
  }, [player, runs, x, y, shown, known, head]);

  const beyond = outcomes && outcomes.C.highestHz > RANGE_HZ.high ? outcomes.C.highestHz : null;
  const curves = drawn?.map(({ name, path, cuts }) => (
    <g key={name} className={`curve ${name}`}>
      <path d={path} />
      {cuts.map((cut) => (
        <path key={cut.at} className="notch" d={`M${cut.x} ${cut.y}v9`} />
      ))}
    </g>
  ));

  return (
    <div className="trace" ref={box}>
      <svg width={width} height={height} aria-hidden="true">
        <defs>
          <clipPath id={`${id}shown`}>
            <rect ref={shown} height={height} width="0" />
          </clipPath>
          <clipPath id={`${id}known`}>
            <rect ref={known} height={height} width="0" />
          </clipPath>
        </defs>
        {TICKS_HZ.map((hz) => (
          <g key={hz} className={hz === scenario.nominalHz ? "rule nominal" : "rule"}>
            <line x1="0" x2={width} y1={y(hz)} y2={y(hz)} />
          </g>
        ))}
        <g className="rule limit">
          <line x1="0" x2={width} y1={y(scenario.firstCutHz)} y2={y(scenario.firstCutHz)} />
        </g>
        {SECONDS.map((at) => (
          <g key={at} className="rule">
            <line className="second" x1={x(at)} x2={x(at)} y1={height} y2={height + 5} />
            <text x={x(at)} y={height + 17} textAnchor={at === END_S ? "end" : "middle"}>
              {at === 0 ? "trip" : `${at} s`}
            </text>
          </g>
        ))}
        <line className="trip" x1={x(0)} x2={x(0)} y1="0" y2={height} />
        <g clipPath={`url(#${id}known)`} opacity="0.35">
          {curves}
        </g>
        <g clipPath={`url(#${id}shown)`}>{curves}</g>
        {/* On the side where every island is still at 50 Hz, so no curve runs through a number. */}
        <g className="rule scale">
          {TICKS_HZ.map((hz) => (
            <text key={hz} x="0" y={y(hz) - 5}>
              {hz} Hz
            </text>
          ))}
          <text className="first" x={width - 10} y={y(scenario.firstCutHz) + 14} textAnchor="end">
            {scenario.firstCutHz} Hz: relays start to cut
          </text>
        </g>
        {beyond !== null && (
          <text className="beyond" x={x(3.4)} y="14">
            ↑ C goes on to {beyond.toFixed(1)} Hz, off this scale
          </text>
        )}
        <g ref={head} className="head">
          <line y1="0" y2={height} />
          {CASES.map((name) => (
            <g key={name} className={name}>
              <circle r="4.5" />
              <text x="10">{name}</text>
            </g>
          ))}
        </g>
      </svg>
    </div>
  );
}
