// The way of one event through the services: what both versions of the page say about it.

export const LANGUAGES = {
  edge: "Rust",
  gateway: "Go",
  pulse: "Elixir",
  dispatch: "Kotlin",
  forecast: "Python",
  market: "C#",
  ledger: "Java",
  members: "Ruby",
  copilot: "Python",
} as const;
export type Module = keyof typeof LANGUAGES;

export interface Step {
  id: "order" | "event" | "evidence" | "verdict" | "payment" | "explanation";
  title: string;
  what: string;
  modules: Module[];
}

export const STEPS: Step[] = [
  {
    id: "order",
    title: "The order",
    what: "Before anything happens, forecast says how much the homes can promise, market sells it, and dispatch sends every home one signed order.",
    modules: ["forecast", "market", "dispatch"],
  },
  {
    id: "event",
    title: "The event",
    what: "The unit trips. Every home reacts to its own measurement. Pulse sees the fall a moment later and gives the event its name.",
    modules: ["edge", "pulse"],
  },
  {
    id: "evidence",
    title: "The evidence",
    what: "Each home signs what it did and keeps it until the gateway confirms that it is stored. Its meter reports separately.",
    modules: ["edge", "gateway"],
  },
  {
    id: "verdict",
    title: "The verdict",
    what: "Dispatch compares each home's evidence with its meter and judges every home once.",
    modules: ["dispatch"],
  },
  {
    id: "payment",
    title: "The payment",
    what: "The ledger pays each home exactly once, in books that always add up to zero. Members shows the statement.",
    modules: ["ledger", "members"],
  },
  {
    id: "explanation",
    title: "The explanation",
    what: "The copilot explains the event with its sources and may propose a change. Only a person can approve it.",
    modules: ["copilot"],
  },
];
