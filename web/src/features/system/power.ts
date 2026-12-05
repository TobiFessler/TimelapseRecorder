import type { Throttled } from "@/shared/api/generated";
import type { Tone } from "@/features/status/format";

export type PowerWarning = { title: string; tone: Tone };

export const POWER_ADVICE =
  "Netzteil oder Kabel ist zu schwach: das offizielle Netzteil und ein " +
  "kurzes, dickes Kabel verwenden.";

/**
 * Under-voltage now, or since boot: a weak supply makes installs crash and
 * files come out empty. Null without it, or off a Pi.
 */
export function powerWarning(throttled: Throttled | null): PowerWarning | null {
  if (throttled?.under_voltage) {
    return { title: "Unterspannung jetzt!", tone: "bad" };
  }
  if (throttled?.under_voltage_occurred) {
    return { title: "Unterspannung seit dem Start", tone: "warn" };
  }
  return null;
}
