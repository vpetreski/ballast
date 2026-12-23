import type { ReactNode } from "react";
import type { Module } from "../journey.ts";
import type { Answered, NoAnswer } from "./api.ts";

const WORDS: Record<NoAnswer["why"], string> = {
  away: "is not available. This part fills in when it is.",
  empty: "has nothing for this yet.",
  unreadable: "answered in a form this page does not understand.",
};
/** The same reasons, after the service had already said something. */
const NOW: Record<NoAnswer["why"], string> = {
  away: "has stopped answering",
  empty: "has nothing for this any more",
  unreadable: "now answers in a form this page does not understand",
};

/** Shows what one service said. Its trouble stays inside this panel. */
export function Panel<T>({
  service,
  answer,
  children,
}: {
  service: Module;
  answer: Answered<T>;
  children: (data: T) => ReactNode;
}) {
  if (answer.data !== undefined) {
    return (
      <div className="panel" data-service={service}>
        {children(answer.data)}
        {answer.error && (
          <p className="calm">
            The {service} service {NOW[answer.error.why]}. This is what it said last.
          </p>
        )}
      </div>
    );
  }
  return (
    <div className="panel" data-service={service} data-trouble={answer.error?.why}>
      <p className="calm">
        {answer.error
          ? `The ${service} service ${WORDS[answer.error.why]}`
          : answer.fetchStatus === "idle"
            ? `Nothing to ask the ${service} service yet.`
            : `Asking the ${service} service.`}
      </p>
    </div>
  );
}

export function Facts({ children }: { children: ReactNode }) {
  return <dl className="numbers">{children}</dl>;
}
export function Fact({ name, children, tone }: { name: string; children: ReactNode; tone?: "bad" }) {
  return (
    <div data-tone={tone}>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}
