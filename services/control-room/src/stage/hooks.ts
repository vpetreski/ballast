import { type RefObject, useEffect, useState, useSyncExternalStore } from "react";
import type { Player } from "./player.ts";

/** The size of an element, now and whenever it changes. */
export function useSize(ref: RefObject<Element | null>): { width: number; height: number } {
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    if (!ref.current) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, [ref]);
  return size;
}

/** The physics is sampled every 20 ms. Numbers on the page need no finer clock, so React is not asked for more. */
export const useTime = (player: Player): number =>
  useSyncExternalStore(player.subscribe, () => Math.round(player.time * 50) / 50);

export const usePlaying = (player: Player): boolean =>
  useSyncExternalStore(player.subscribe, () => player.playing);

export const useSpeed = (player: Player): number =>
  useSyncExternalStore(player.subscribe, () => player.speed);
