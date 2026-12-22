// The live picture of the grid, pushed by pulse as server-sent events.
import { useEffect, useState } from "react";
import { type Picture, picture } from "./shapes.ts";

/** `null` marks a hole: the stream was interrupted there, and the line must not pretend otherwise. */
export type History = (Picture | null)[];
export const WINDOW_US = 60_000_000;

/** Adds one picture. Late ones are dropped, a clock that went back starts a new history, and what left the window is forgotten. */
export function extend(history: History, next: Picture): History {
  const last = history.findLast((p) => p !== null);
  if (last && next.at_us <= last.at_us) return last.at_us - next.at_us > WINDOW_US ? [next] : history;
  const from = history.findIndex((p) => p !== null && p.at_us >= next.at_us - WINDOW_US);
  return from === -1 ? [next] : [...history.slice(from), next];
}

export const interrupt = (history: History): History =>
  history.length === 0 || history.at(-1) === null ? history : [...history, null];

export type Link = "connecting" | "live" | "interrupted";

const FIRST_WAIT_MS = 1_000;
const LONGEST_WAIT_MS = 15_000;

export function useGridStream(): { link: Link; history: History } {
  const [link, setLink] = useState<Link>("connecting");
  const [history, setHistory] = useState<History>([]);

  useEffect(() => {
    let source: EventSource | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let wait = FIRST_WAIT_MS;

    const connect = () => {
      const opened = new EventSource("/api/pulse/v1/grid/stream");
      source = opened;
      opened.onmessage = ({ data }: MessageEvent<string>) => {
        const read = picture.safeParse(parsed(data));
        if (!read.success) return;
        wait = FIRST_WAIT_MS;
        setLink("live");
        setHistory((history) => extend(history, read.data));
      };
      opened.onerror = () => {
        setLink("interrupted");
        setHistory(interrupt);
        // A browser reconnects by itself when a connection breaks, but gives up for good when a server answers with an
        // error, which is exactly what happens while pulse restarts. So the waiting is done here, for both.
        opened.close();
        timer = setTimeout(connect, wait);
        wait = Math.min(wait * 2, LONGEST_WAIT_MS);
      };
    };
    connect();
    return () => {
      source?.close();
      clearTimeout(timer);
    };
  }, []);

  return { link, history };
}

function parsed(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}
