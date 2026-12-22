import type { ReactNode } from "react";
import { LANGUAGES, STEPS, type Step } from "./journey.ts";
import { moduleUrl } from "./links.ts";

/** Without `facts` this is a description; the live page fills in what really happened. */
export function Steps({ facts }: { facts?: Record<Step["id"], { done: boolean; shown: ReactNode }> }) {
  return (
    <ol className="steps">
      {STEPS.map(({ id, title, what, modules }) => (
        <li key={id} className="step" data-step={id} data-state={facts?.[id].done ? "done" : "open"}>
          <div>
            <h3>{title}</h3>
            <p className="what">{what}</p>
          </div>
          {facts && <div className="facts">{facts[id].shown}</div>}
          <p className="modules">
            {modules.map((name) => (
              <span key={name}>
                <a href={moduleUrl(name)}>{name}</a> in {LANGUAGES[name]}
                <br />
              </span>
            ))}
          </p>
        </li>
      ))}
    </ol>
  );
}

export function Journey() {
  return (
    <section className="journey" aria-labelledby="journey">
      <h2 id="journey">Two seconds of physics, six steps around them</h2>
      <p>
        This page runs only the physics. The whole system carries every event from the order to the
        explanation, through nine services behind this page. With Docker, <code>./ballast up</code> starts it
        on your own machine.
      </p>
      <Steps />
    </section>
  );
}
