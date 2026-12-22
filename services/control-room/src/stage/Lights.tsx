import { type RefObject, useEffect, useRef } from "react";
import { lights } from "./island.ts";
import { boxIn, type Dark, painter, progress } from "./lights.ts";
import type { Player } from "./player.ts";

const LIGHTS = lights();

interface Props {
  /** What to draw next, asked at every change. `time` counts as in `dark`. */
  player: Pick<Player, "subscribe" | "time">;
  /** One list of cuts per island, in the order of the `[data-island]` elements inside `stage`. */
  dark: Dark[][];
  stage: RefObject<HTMLElement | null>;
}

/** One canvas behind the whole stage. The layout decides where the islands are; this only follows it. */
export function Lights({ player, dark, stage }: Props) {
  const ref = useRef<HTMLCanvasElement>(null);
  const latest = useRef(dark);
  const repaint = useRef(() => {});

  useEffect(() => {
    const [canvas, area] = [ref.current, stage.current];
    if (!canvas || !area) return;
    let brush = painter(canvas, LIGHTS);
    canvas.dataset["painter"] = brush?.kind ?? "none";
    let boxes: DOMRect[] = [];
    let asked = 0;
    let density = 1;
    let drawn = "";

    const paint = () => {
      asked = 0;
      const islands = boxes.map((box, n) => ({ box, dark: latest.current[n] ?? [] }));
      const scene = { time: player.time, islands };
      // Most frames of the event change no light.
      const wanted = progress(scene);
      if (wanted === drawn) return;
      brush?.paint(scene, canvas.width, canvas.height, density);
      drawn = wanted;
      canvas.dataset["paints"] = String(Number(canvas.dataset["paints"] ?? 0) + 1);
    };
    const ask = () => {
      if (asked === 0) asked = requestAnimationFrame(paint);
    };
    const measure = () => {
      const origin = area.getBoundingClientRect();
      density = Math.min(window.devicePixelRatio, 3);
      canvas.width = Math.round(origin.width * density);
      canvas.height = Math.round(origin.height * density);
      boxes = [...area.querySelectorAll("[data-island]")].map((e) =>
        boxIn(e.getBoundingClientRect(), origin),
      );
      drawn = "nothing";
      // At once and not on the next frame: a canvas with a new size is empty, and the browser would show it like that.
      cancelAnimationFrame(asked);
      paint();
    };
    const lost = (event: Event) => event.preventDefault();
    const restored = () => {
      brush = painter(canvas, LIGHTS);
      drawn = "nothing";
      ask();
    };

    const observer = new ResizeObserver(measure);
    observer.observe(area);
    canvas.addEventListener("webglcontextlost", lost);
    canvas.addEventListener("webglcontextrestored", restored);
    const unsubscribe = player.subscribe(ask);
    repaint.current = ask;
    measure();
    return () => {
      unsubscribe();
      observer.disconnect();
      canvas.removeEventListener("webglcontextlost", lost);
      canvas.removeEventListener("webglcontextrestored", restored);
      cancelAnimationFrame(asked);
    };
  }, [player, stage]);

  useEffect(() => {
    latest.current = dark;
    repaint.current();
  }, [dark]);

  return <canvas ref={ref} className="lights" />;
}
