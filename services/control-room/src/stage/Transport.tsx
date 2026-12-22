import { END_S, START_S } from "../physics/run.ts";
import { seconds } from "../words.ts";
import { usePlaying, useSpeed, useTime } from "./hooks.ts";
import type { Player } from "./player.ts";

export const SPEEDS = [
  { speed: 1, label: "Real time" },
  { speed: 1 / 5, label: "5× slower" },
  { speed: 1 / 20, label: "20× slower" },
] as const;

/** Sits exactly under the trace: the thumb of the slider is the playhead. */
export function Scrubber({ player }: { player: Player }) {
  const time = useTime(player);
  return (
    <input
      className="scrubber"
      type="range"
      aria-label="Moment, in seconds after the trip"
      aria-valuetext={`${seconds(time)} seconds`}
      min={START_S}
      max={END_S}
      step={0.02}
      value={time}
      onChange={(event) => {
        player.pause();
        player.seek(event.currentTarget.valueAsNumber);
      }}
    />
  );
}

export function Transport({ player }: { player: Player }) {
  const time = useTime(player);
  const playing = usePlaying(player);
  const speed = useSpeed(player);
  const over = time >= END_S;
  return (
    <div className="transport">
      <button type="button" className="play" onClick={() => (playing ? player.pause() : player.play())}>
        {playing ? "Pause" : over ? "Play again" : "Play"}
      </button>
      <button type="button" onClick={() => player.reset()}>
        Reset
      </button>
      <fieldset className="speeds">
        <legend className="unseen">Speed</legend>
        {SPEEDS.map((choice) => (
          <label key={choice.label}>
            <input
              type="radio"
              name="speed"
              checked={speed === choice.speed}
              onChange={() => player.setSpeed(choice.speed)}
            />
            <span>{choice.label}</span>
          </label>
        ))}
      </fieldset>
      <p className="clock">
        <b>{seconds(time)} s</b> <span>{time < 0 ? "until the trip" : "after the trip"}</span>
      </p>
    </div>
  );
}
