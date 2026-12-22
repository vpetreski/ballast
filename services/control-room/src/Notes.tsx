import { fileUrl, moduleUrl } from "./links.ts";
import scenario from "./scenario.json" with { type: "json" };

/** What a careful reader should know before believing the picture. */
export function Notes() {
  return (
    <section className="notes" aria-labelledby="notes">
      <h2 id="notes">What is real on this page</h2>
      <ul>
        <li>
          <h3>The physics runs here</h3>
          Your browser runs the <a href={moduleUrl("edge")}>Rust code of the simulator</a>, compiled to
          WebAssembly. Nothing is recorded and nothing is scripted: move a control and it computes again.
        </li>
        <li>
          <h3>The island is invented</h3>
          Its size, its reserve and its delays are{" "}
          <a href={fileUrl("scenario/island.toml")}>chosen numbers</a>. The nine relay stages are those of
          Great Britain in 2019.
        </li>
        <li>
          <h3>How much is real, where is drawn</h3>
          The simulation says how much demand is cut, and when. Which streets go dark is our drawing: relays
          open whole feeders, so whole neighbourhoods go out.
        </li>
        <li>
          <h3>Why C ends too high</h3>
          Its homes answer a fall that is already over. By then relays have cut the demand, so the late power
          pushes the frequency above {scenario.nominalHz} Hz.
        </li>
        <li>
          <h3>What the model leaves out</h3>
          One frequency for the whole island, no network, no voltage, and no protection against high
          frequency, which a real grid has.
        </li>
        <li>
          <h3>What happens to the dark streets</h3>
          They stay dark. People reconnect them step by step once the grid is stable, and the model ends
          before that.
        </li>
      </ul>
    </section>
  );
}
