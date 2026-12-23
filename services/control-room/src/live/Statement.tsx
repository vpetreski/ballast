// What one home got for one event, and the way to ask for another home.
import { type FormEvent, useId, useState } from "react";
import { count } from "../words.ts";
import type { Line, Statement } from "./shapes.ts";
import { money } from "./units.ts";

export const sum = (lines: Line[]): number => lines.reduce((all, line) => all + line.amount_micros, 0);

const nameOf = (home: number) => `home-${String(home).padStart(5, "0")}`;

interface Props {
  statement: Statement;
  eventId: string | null;
  awardId: string | null;
}

/** A home's statement holds everything it ever earned. Here stands what belongs to this event, and beside it its period. */
export function EventStatement({ statement: { device_id, currency, lines, held }, eventId, awardId }: Props) {
  const ofEvent = (line: Line) => eventId !== null && line.event_id === eventId;
  const ofPeriod = (line: Line) => !line.event_id && line.award_id === awardId;
  const parts = [
    { name: "For this event", lines: lines.filter(ofEvent) },
    { name: "For this event, set aside: meter and evidence disagree", lines: held.filter(ofEvent) },
    { name: "For standing ready in the whole period", lines: lines.filter(ofPeriod) },
    { name: "For standing ready, set aside", lines: held.filter(ofPeriod) },
  ];
  return (
    <>
      <table className="results statement">
        <caption>Statement of {device_id}</caption>
        {parts
          .filter(({ lines }) => lines.length > 0)
          .map(({ name, lines }) => (
            <tbody key={name}>
              <tr>
                <th scope="rowgroup">{name}</th>
                <td>{money(sum(lines), currency)}</td>
              </tr>
              {lines.map((line, n) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: a statement only ever grows at its end
                <tr key={n} className="part">
                  <th scope="row">{(line.kind ?? "entry").toLowerCase()}</th>
                  <td>{money(line.amount_micros, currency)}</td>
                </tr>
              ))}
            </tbody>
          ))}
      </table>
      {!lines.some(ofEvent) && <p className="calm">Nothing is paid to {device_id} for this event.</p>}
    </>
  );
}

/** Ten thousand homes are too many for a list, but each has a number. */
export function HomePicker({ homes, onPick }: { homes: number; onPick: (device: string) => void }) {
  const id = useId();
  const [text, setText] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const pick = (event: FormEvent) => {
    event.preventDefault();
    const home = Number(/^\s*(?:home-)?(\d+)\s*$/i.exec(text)?.[1]);
    const known = home >= 1 && home <= homes;
    setProblem(known ? null : `The homes of this island are ${nameOf(1)} to ${nameOf(homes)}.`);
    if (known) onPick(nameOf(home));
  };
  return (
    <form className="decide" onSubmit={pick}>
      <label htmlFor={id}>Another home, 1 to {count(homes)}</label>
      <input
        id={id}
        type="text"
        inputMode="numeric"
        value={text}
        onChange={(event) => setText(event.currentTarget.value)}
      />
      <button type="submit">Show its statement</button>
      <p role="status">{problem}</p>
    </form>
  );
}
