import { type UseQueryResult, useQuery } from "@tanstack/react-query";
import type { z } from "zod";
import type { Module } from "../journey.ts";

export type Trouble = "away" | "empty" | "unreadable";

/** Why there is nothing to show. None of the reasons stops the rest of the page. */
export class NoAnswer extends Error {
  readonly why: Trouble;
  constructor(why: Trouble) {
    super(why);
    this.why = why;
  }
}

/** Longer than any service should need, shorter than a visitor's patience. */
const PATIENCE_MS = 8_000;

export async function ask<S extends z.ZodType>(
  service: Module,
  path: string,
  shape: S,
): Promise<z.output<S>> {
  let response: Response;
  let body: unknown;
  try {
    response = await fetch(`/api/${service}/v1/${path}`, { signal: AbortSignal.timeout(PATIENCE_MS) });
    if (response.status === 404) throw new NoAnswer("empty");
    if (!response.ok) throw new NoAnswer("away");
    body = await response.json();
  } catch (error) {
    throw error instanceof NoAnswer
      ? error
      : new NoAnswer(error instanceof SyntaxError ? "unreadable" : "away");
  }
  const read = shape.safeParse(body);
  if (!read.success) throw new NoAnswer("unreadable");
  return read.data;
}

export type Answered<T> = UseQueryResult<T, NoAnswer>;

/** Asks again and again. `path` null means that what is needed to ask is not known yet. */
export function useService<S extends z.ZodType>(
  service: Module,
  path: string | null,
  shape: S,
  every: number | ((data: z.output<S> | undefined) => number | false),
): Answered<z.output<S>> {
  return useQuery<z.output<S>, NoAnswer>({
    queryKey: [service, path],
    queryFn: () => ask(service, path ?? "", shape),
    enabled: path !== null,
    // Asking again on the usual rhythm is the retry.
    retry: false,
    refetchInterval: typeof every === "number" ? every : (query) => every(query.state.data),
  });
}

/** Sends an order of the visitor. Returns null when it was accepted, else a sentence that says what happened. */
export async function send(service: Module, path: string, body: object): Promise<string | null> {
  try {
    const response = await fetch(`/api/${service}/v1/${path}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
      signal: AbortSignal.timeout(PATIENCE_MS),
    });
    if (response.ok) return null;
    if (response.status === 401 || response.status === 403)
      return `Only a signed-in operator can do this. The ${service} service refused.`;
    if (response.status >= 500) return `The ${service} service is not available right now.`;
    const answer: unknown = await response.json().catch(() => null);
    const reason =
      answer !== null && typeof answer === "object" && "error" in answer ? String(answer.error) : "";
    return reason === "" ? `The ${service} service refused.` : `The ${service} service refused: ${reason}.`;
  } catch {
    return `The ${service} service did not answer. It may still have received this.`;
  }
}
