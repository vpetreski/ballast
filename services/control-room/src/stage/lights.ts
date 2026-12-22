// Draws the lights of several islands on one canvas: WebGL 2 where there is one, plain canvas where there is not.
import { ASPECT, LIGHTS, type Light } from "./island.ts";

/** From `at` on, all lights with a rank below `below` are out. */
export interface Dark {
  at: number;
  below: number;
}

export interface Scene {
  time: number;
  islands: { box: DOMRect; dark: Dark[] }[];
}

export interface Painter {
  kind: "webgl" | "canvas";
  paint(scene: Scene, width: number, height: number, density: number): void;
}

/** A lamp needs a moment to go dark. Seconds of the simulation, so slow motion shows it slowly. */
const FADE_S = 0.04;
/** After this the last glimmer is too weak for a screen. */
const DARK_AFTER_S = FADE_S * 8;

/** How far each fade has come. Two scenes with the same answer look the same, so the second need not be drawn. */
export const progress = ({ time, islands }: Scene): string =>
  islands
    .map(({ dark }) =>
      dark.map(({ at, below }) => `${below}:${Math.min(Math.max(time - at, -1e-9), DARK_AFTER_S)}`).join(),
    )
    .join("|");

/** The scenario has nine stages. */
const MOST_CUTS = 10;

const VERTEX = `#version 300 es
in vec2 a_at;
in vec3 a_look;                        // rank, brightness, warmth
uniform vec2 u_canvas;
uniform vec4 u_box;                    // left, top, width, height in device pixels
uniform vec2 u_dark[${MOST_CUTS}];     // when, below which rank
uniform float u_time;
uniform float u_size;
uniform bool u_glow;
out vec3 v_colour;

void main() {
  float off = 1e9;
  for (int n = 0; n < ${MOST_CUTS}; n++) {
    if (a_look.x < u_dark[n].y) { off = u_dark[n].x; break; }
  }
  float lit = u_time < off ? 1.0 : exp((off - u_time) / ${FADE_S});
  vec3 lamp = mix(vec3(1.0, 0.92, 0.78), vec3(1.0, 0.66, 0.30), a_look.z);
  vec3 dead = vec3(0.20, 0.25, 0.295);
  v_colour = u_glow ? lamp * lit * a_look.y * 0.2 : mix(dead, lamp * a_look.y * 1.05, lit);
  vec2 at = (u_box.xy + a_at * u_box.zw) / u_canvas;
  gl_Position = vec4(at.x * 2.0 - 1.0, 1.0 - at.y * 2.0, 0.0, 1.0);
  gl_PointSize = u_glow ? u_size * 9.0 : u_size * mix(0.85, 1.25, a_look.y * lit);
}`;

const FRAGMENT = `#version 300 es
precision mediump float;
in vec3 v_colour;
uniform bool u_glow;
out vec4 colour;

void main() {
  float from = length(gl_PointCoord - 0.5) * 2.0;
  float strength = u_glow ? pow(max(1.0 - from, 0.0), 2.0) : 1.0 - smoothstep(0.65, 1.0, from);
  vec3 light = v_colour * strength;
  // Alpha is at least the brightest channel. Less is not a colour in premultiplied alpha, and a wide-gamut screen shows nothing.
  colour = vec4(light, max(light.r, max(light.g, light.b)));
}`;

const GLOW_FOR = 4;

/** Lights keep their size on the island, but never shrink below what a screen can show. */
const lampSize = (box: DOMRect, density: number) => Math.max(1.5, (box.width * density) / 360);

function webgl(canvas: HTMLCanvasElement, lights: Light[]): Painter | null {
  // Where the processor has to play the graphics card, the plain canvas is much faster.
  const gl = canvas.getContext("webgl2", {
    alpha: true,
    premultipliedAlpha: true,
    antialias: false,
    failIfMajorPerformanceCaveat: true,
  });
  if (!gl) return null;
  const program = gl.createProgram();
  for (const [kind, source] of [
    [gl.VERTEX_SHADER, VERTEX],
    [gl.FRAGMENT_SHADER, FRAGMENT],
  ] as const) {
    const shader = gl.createShader(kind);
    if (!shader) return null;
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  // biome-ignore lint/correctness/useHookAtTopLevel: a WebGL call, not a React hook
  gl.useProgram(program);

  // The glow is soft, so every fourth lamp can glow for its neighbours. Those come first.
  const glowing = lights.length / GLOW_FOR;
  const ordered = [
    ...lights.filter((_, n) => n % GLOW_FOR === 0),
    ...lights.filter((_, n) => n % GLOW_FOR !== 0),
  ];
  const data = new Float32Array(ordered.flatMap((l) => [l.x, l.y, l.rank, l.brightness, l.warmth]));
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
  for (const [name, size, offset] of [
    ["a_at", 2, 0],
    ["a_look", 3, 8],
  ] as const) {
    const where = gl.getAttribLocation(program, name);
    gl.enableVertexAttribArray(where);
    gl.vertexAttribPointer(where, size, gl.FLOAT, false, 20, offset);
  }
  const uniform = (name: string) => gl.getUniformLocation(program, name);
  const at = {
    canvas: uniform("u_canvas"),
    box: uniform("u_box"),
    dark: uniform("u_dark"),
    time: uniform("u_time"),
    size: uniform("u_size"),
    glow: uniform("u_glow"),
  };
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.ONE, gl.ONE);

  return {
    kind: "webgl",
    paint({ time, islands }, width, height, density) {
      gl.viewport(0, 0, width, height);
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform2f(at.canvas, width, height);
      gl.uniform1f(at.time, time);
      for (const { box, dark } of islands) {
        gl.uniform4f(at.box, box.x * density, box.y * density, box.width * density, box.height * density);
        gl.uniform2fv(
          at.dark,
          Array.from({ length: MOST_CUTS }, (_, n) => [dark[n]?.at ?? 0, dark[n]?.below ?? 0]).flat(),
        );
        gl.uniform1f(at.size, lampSize(box, density));
        gl.uniform1i(at.glow, 1);
        gl.drawArrays(gl.POINTS, 0, glowing);
        gl.uniform1i(at.glow, 0);
        gl.drawArrays(gl.POINTS, 0, lights.length);
      }
    },
  };
}

function plain(canvas: HTMLCanvasElement, lights: Light[]): Painter | null {
  const context = canvas.getContext("2d");
  if (!context) return null;
  // Changing the colour is what costs time here, so the lights are drawn colour by colour.
  const shades = 6;
  const colour = (n: number) => `rgb(${150 + n * 21} ${112 + n * 23} ${62 + n * 24})`;
  const groups = Array.from({ length: shades }, (_, n) =>
    lights.filter((l) => Math.min(Math.floor(l.brightness * shades), shades - 1) === n),
  );
  return {
    kind: "canvas",
    paint({ time, islands }, width, height, density) {
      context.clearRect(0, 0, width, height);
      for (const { box, dark } of islands) {
        const size = lampSize(box, density) * 0.9;
        const out = dark.reduce((most, d) => (time >= d.at ? Math.max(most, d.below) : most), 0);
        const dots = (group: Light[], wanted: (l: Light) => boolean) => {
          for (const l of group) {
            if (wanted(l)) {
              context.fillRect(
                (box.x + l.x * box.width) * density,
                (box.y + l.y * box.height) * density,
                size,
                size,
              );
            }
          }
        };
        context.fillStyle = "rgb(51 64 75)";
        dots(lights, (l) => l.rank < out);
        for (const [n, group] of groups.entries()) {
          context.fillStyle = colour(n);
          dots(group, (l) => l.rank >= out);
        }
      }
    },
  };
}

export const painter = (canvas: HTMLCanvasElement, lights: Light[]): Painter | null =>
  webgl(canvas, lights) ?? plain(canvas, lights);

/** The largest box of the island's shape that fits into `space`, in the middle of it. */
export function boxIn(space: DOMRect, origin: DOMRect): DOMRect {
  const width = Math.min(space.width, space.height * ASPECT);
  const height = width / ASPECT;
  return new DOMRect(
    space.x - origin.x + (space.width - width) / 2,
    space.y - origin.y + (space.height - height) / 2,
    width,
    height,
  );
}

export const darkness = (cuts: { at: number; cutMw: number }[], demandMw: number): Dark[] =>
  cuts.map(({ at, cutMw }) => ({ at, below: Math.round((cutMw / demandMw) * LIGHTS) }));
