// The one clock of the stage. Everything drawn is a function of `time`, so playing, pausing and scrubbing cannot disagree.

export interface Track {
  start: number;
  end: number;
}

/** The longest step one frame may take. Slow frames still keep real time; a tab that slept does not jump over the event. */
const LONGEST_FRAME_MS = 500;

export function advance(time: number, elapsedMs: number, speed: number, { start, end }: Track): number {
  const step = (Math.min(Math.max(elapsedMs, 0), LONGEST_FRAME_MS) / 1000) * speed;
  return Math.min(Math.max(time + step, start), end);
}

export class Player {
  readonly track: Track;
  time: number;
  /** The latest moment shown since the last reset. What lies beyond it is not drawn, so the page never tells the end first. */
  seen: number;
  playing = false;
  speed: number;
  #listeners = new Set<() => void>();
  #frame = 0;
  #last = 0;

  constructor(track: Track, speed: number) {
    this.track = track;
    this.time = track.start;
    this.seen = track.start;
    this.speed = speed;
  }

  subscribe = (listener: () => void): (() => void) => {
    this.#listeners.add(listener);
    return () => this.#listeners.delete(listener);
  };

  #tell() {
    this.seen = Math.max(this.seen, this.time);
    for (const listener of this.#listeners) listener();
  }

  seek(time: number) {
    this.time = Math.min(Math.max(time, this.track.start), this.track.end);
    this.#tell();
  }

  setSpeed(speed: number) {
    this.speed = speed;
    this.#tell();
  }

  play() {
    if (this.playing) return;
    if (this.time >= this.track.end) this.time = this.track.start;
    this.playing = true;
    this.#last = performance.now();
    this.#frame = requestAnimationFrame(this.#tick);
    this.#tell();
  }

  pause() {
    this.playing = false;
    cancelAnimationFrame(this.#frame);
    this.#tell();
  }

  reset() {
    this.time = this.track.start;
    this.seen = this.track.start;
    this.pause();
  }

  #tick = (now: number) => {
    this.time = advance(this.time, now - this.#last, this.speed, this.track);
    this.#last = now;
    if (this.time >= this.track.end) this.playing = false;
    else this.#frame = requestAnimationFrame(this.#tick);
    this.#tell();
  };
}
