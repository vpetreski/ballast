/* tslint:disable */
/* eslint-disable */

/**
 * Which of the three runs to tell.
 */
export enum Case {
    /**
     * Conventional reserve alone.
     */
    A = 0,
    /**
     * Homes that act on the frequency they measure themselves.
     */
    B = 1,
    /**
     * The same homes, commanded through the cloud.
     */
    C = 2,
}

/**
 * One run of the island, from rest through the trip.
 */
export class Island {
    free(): void;
    [Symbol.dispose](): void;
    /**
     * Demand cut off by the relays in MW, from sample `from` on.
     */
    cut_mw(from: number): Float32Array;
    /**
     * Grid frequency in Hz, from sample `from` on.
     */
    frequency_hz(from: number): Float32Array;
    /**
     * What the homes export together in MW, from sample `from` on.
     */
    homes_mw(from: number): Float32Array;
    /**
     * Any number left out keeps its value from `scenario/island.toml`.
     *
     * # Errors
     * Throws when a number lies outside what the model is meant for.
     */
    constructor(_case: Case, homes_mw?: number | null, inertia_s?: number | null, round_trip_s?: number | null);
    /**
     * Samples taken per simulated second.
     */
    static samples_per_s(): number;
    /**
     * Runs until `seconds` after the start, or does nothing if that moment has passed.
     */
    step_to(seconds: number): void;
    /**
     * The lowest frequency so far, in Hz.
     */
    readonly nadir_hz: number;
    /**
     * When the unit trips, in seconds after the start.
     */
    readonly trip_at_s: number;
}

export type InitInput = RequestInfo | URL | Response | BufferSource | WebAssembly.Module;

export interface InitOutput {
    readonly memory: WebAssembly.Memory;
    readonly __wbg_island_free: (a: number, b: number) => void;
    readonly island_cut_mw: (a: number, b: number) => [number, number];
    readonly island_frequency_hz: (a: number, b: number) => [number, number];
    readonly island_homes_mw: (a: number, b: number) => [number, number];
    readonly island_nadir_hz: (a: number) => number;
    readonly island_new: (a: number, b: number, c: number, d: number, e: number, f: number, g: number) => [number, number, number];
    readonly island_samples_per_s: () => number;
    readonly island_step_to: (a: number, b: number) => void;
    readonly island_trip_at_s: (a: number) => number;
    readonly __wbindgen_externrefs: WebAssembly.Table;
    readonly __wbindgen_free: (a: number, b: number, c: number) => void;
    readonly __externref_table_dealloc: (a: number) => void;
    readonly __wbindgen_start: () => void;
}

export type SyncInitInput = BufferSource | WebAssembly.Module;

/**
 * Instantiates the given `module`, which can either be bytes or
 * a precompiled `WebAssembly.Module`.
 *
 * @param {{ module: SyncInitInput }} module - Passing `SyncInitInput` directly is deprecated.
 *
 * @returns {InitOutput}
 */
export function initSync(module: { module: SyncInitInput } | SyncInitInput): InitOutput;

/**
 * If `module_or_path` is {RequestInfo} or {URL}, makes a request and
 * for everything else, calls `WebAssembly.instantiate` directly.
 *
 * @param {{ module_or_path: InitInput | Promise<InitInput> }} module_or_path - Passing `InitInput` directly is deprecated.
 *
 * @returns {Promise<InitOutput>}
 */
export default function __wbg_init (module_or_path?: { module_or_path: InitInput | Promise<InitInput> } | InitInput | Promise<InitInput>): Promise<InitOutput>;
