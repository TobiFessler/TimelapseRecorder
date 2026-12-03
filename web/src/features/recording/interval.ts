export type Unit = "s" | "min";

/** The interval as typed: the amount stays text until it is sent. */
export type IntervalInput = { amount: string; unit: Unit };

const UNIT_S: Record<Unit, number> = { s: 1, min: 60 };

// The README's table of typical intervals.
export const PRESETS: IntervalInput[] = [
  { amount: "10", unit: "s" },
  { amount: "30", unit: "s" },
  { amount: "60", unit: "s" },
  { amount: "5", unit: "min" },
  { amount: "30", unit: "min" },
];

/**
 * Seconds from the input; a decimal comma is fine. Anything else gives
 * NaN or 0, which the server refuses at the field, so it alone validates.
 */
export function toSeconds({ amount, unit }: IntervalInput): number {
  return Number(amount.trim().replace(",", ".")) * UNIT_S[unit];
}

/** The input for a number of seconds: whole minutes from 2 min on. */
export function fromSeconds(seconds: number): IntervalInput {
  const minutes = seconds >= 120 && seconds % 60 === 0;
  const amount = minutes ? seconds / 60 : seconds;
  return {
    amount: String(amount).replace(".", ","),
    unit: minutes ? "min" : "s",
  };
}

/** An interval for reading, e.g. `30 s` or `5 min`. */
export function formatInterval(seconds: number): string {
  const { amount, unit } = fromSeconds(seconds);
  return `${amount} ${unit}`;
}
