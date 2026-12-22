import { CASES, type CaseName, type Outcome } from "../physics/run.ts";
import { count, hertz, lights, percent } from "../words.ts";
import { ISLANDS } from "./Stage.tsx";

/** The same event as the picture and the trace, for reading and for screen readers. */
export function Results({ outcomes }: { outcomes: Record<CaseName, Outcome> }) {
  return (
    <table className="results">
      <caption>How the event ends on each island, with the settings chosen</caption>
      <thead>
        <tr>
          <th scope="col">In the end</th>
          <th scope="col">Lowest frequency</th>
          <th scope="col" className="wide">
            Reached after
          </th>
          <th scope="col" className="wide">
            First cut after
          </th>
          <th scope="col">Lights out</th>
        </tr>
      </thead>
      <tbody>
        {CASES.map((name) => {
          const { lowestHz, lowestAt, firstCutAt, cutMw } = outcomes[name];
          return (
            <tr key={name}>
              <th scope="row">
                <b>{name}</b> <span className="wide">{ISLANDS[name].title}</span>
              </th>
              <td>{hertz(lowestHz)} Hz</td>
              <td className="wide">{lowestAt.toFixed(2)} s</td>
              <td className="wide">{firstCutAt === null ? "never" : `${firstCutAt.toFixed(2)} s`}</td>
              <td>{cutMw === 0 ? "none" : `${count(lights(cutMw))} (${percent(cutMw)})`}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
