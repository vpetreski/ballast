import type { Settings } from "../physics/run.ts";
import { INERTIA, ROUND_TRIP } from "../physics/sweep.ts";
import scenario from "../scenario.json" with { type: "json" };

export const USUAL: Settings = {
  roundTripS: scenario.roundTripS,
  inertiaS: scenario.inertiaS,
  homesMw: scenario.awardedMw,
};

const LABELS_MW = (scenario.homes * scenario.ratedPowerW) / 1e6;

export const KNOBS = [
  {
    key: "roundTripS",
    label: "Cloud round trip",
    unit: "s",
    min: ROUND_TRIP.min,
    max: ROUND_TRIP.max,
    step: ROUND_TRIP.step,
    digits: 2,
    help: "To the data centre and back. Only C waits for it.",
  },
  {
    key: "inertiaS",
    label: "Inertia",
    unit: "s",
    min: INERTIA.min,
    max: INERTIA.max,
    step: INERTIA.step,
    digits: 1,
    help: "Energy in the spinning machines, in seconds of the whole demand. The more, the slower the fall.",
  },
  {
    key: "homesMw",
    label: "Power sold by the homes",
    unit: "MW",
    min: 0,
    max: LABELS_MW,
    step: 1,
    digits: 0,
    help: `From ${scenario.homes.toLocaleString("en-US")} batteries. The lost unit made ${scenario.lostMw}\u00a0MW.`,
  },
] as const satisfies { key: keyof Settings; [more: string]: unknown }[];

interface Props {
  settings: Settings;
  onChange: (settings: Settings) => void;
}

export function Controls({ settings, onChange }: Props) {
  const usual = KNOBS.every(({ key }) => settings[key] === USUAL[key]);
  return (
    <form className="controls" aria-label="Change the island" onSubmit={(event) => event.preventDefault()}>
      {KNOBS.map((knob) => (
        <div key={knob.key} className="knob">
          <label htmlFor={knob.key}>{knob.label}</label>
          <output htmlFor={knob.key}>
            {settings[knob.key].toFixed(knob.digits)} {knob.unit}
          </output>
          <input
            id={knob.key}
            type="range"
            min={knob.min}
            max={knob.max}
            step={knob.step}
            value={settings[knob.key]}
            aria-valuetext={`${settings[knob.key].toFixed(knob.digits)} ${knob.unit}`}
            aria-describedby={`${knob.key}-help`}
            onChange={(event) => onChange({ ...settings, [knob.key]: event.currentTarget.valueAsNumber })}
          />
          <p id={`${knob.key}-help`}>{knob.help}</p>
        </div>
      ))}
      <button type="button" disabled={usual} onClick={() => onChange(USUAL)}>
        Back to the usual island
      </button>
    </form>
  );
}
