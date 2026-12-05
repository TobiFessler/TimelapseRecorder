import { describe, expect, it } from "vitest";
import { powerWarning } from "./power";

const NO_THROTTLE = {
  under_voltage: false,
  freq_capped: false,
  throttled: false,
  soft_temp_limit: false,
  under_voltage_occurred: false,
  freq_capped_occurred: false,
  throttled_occurred: false,
  soft_temp_limit_occurred: false,
};

describe("powerWarning", () => {
  it.each([
    [null, null],
    [NO_THROTTLE, null],
    [{ ...NO_THROTTLE, throttled: true, throttled_occurred: true }, null],
    [
      { ...NO_THROTTLE, under_voltage_occurred: true },
      { title: "Unterspannung seit dem Start", tone: "warn" },
    ],
    [
      // The test Pi on its weak supply: 0x50005.
      {
        ...NO_THROTTLE,
        under_voltage: true,
        throttled: true,
        under_voltage_occurred: true,
        throttled_occurred: true,
      },
      { title: "Unterspannung jetzt!", tone: "bad" },
    ],
  ])("warns of under-voltage only (%#)", (throttled, warning) => {
    expect(powerWarning(throttled)).toEqual(warning);
  });
});
