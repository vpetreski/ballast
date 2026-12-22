// Integers on the wire, words on the page.
const number = (value: number, digits: number) =>
  value.toLocaleString("en-US", { maximumFractionDigits: digits });

export const power = (watts: number): string =>
  Math.abs(watts) >= 1e6
    ? `${number(watts / 1e6, 1)} MW`
    : Math.abs(watts) >= 1e3
      ? `${number(watts / 1e3, 1)} kW`
      : `${number(watts, 0)} W`;

export const energy = (joules: number): string =>
  Math.abs(joules) >= 3.6e9
    ? `${number(joules / 3.6e9, 2)} MWh`
    : Math.abs(joules) >= 3.6e6
      ? `${number(joules / 3.6e6, 2)} kWh`
      : `${number(joules / 1e3, 1)} kJ`;

/** Millionths of a currency unit, all six digits: the ledger does not round, so the page does not either. */
export const money = (micros: number, currency: string): string =>
  `${micros < 0 ? "−" : ""}${(Math.abs(micros) / 1e6).toLocaleString("en-US", { minimumFractionDigits: 6 })} ${currency}`;

export const price = (micros: number, currency: string): string => `${number(micros / 1e6, 2)} ${currency}`;

/** Scenario time as a clock: hours, minutes and seconds since the scenario began. */
export function clock(us: number): string {
  const seconds = Math.floor(us / 1e6);
  const two = (value: number) => String(value).padStart(2, "0");
  return `${two(Math.floor(seconds / 3600))}:${two(Math.floor(seconds / 60) % 60)}:${two(seconds % 60)}`;
}
