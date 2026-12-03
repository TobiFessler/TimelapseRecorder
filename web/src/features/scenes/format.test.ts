import { describe, expect, it } from "vitest";
import { makeScene } from "@/test/scenes";
import { formatSpan, moved, sceneFacts, thumbUrl } from "./format";

describe("scene format", () => {
  it.each([
    [7 * 86400, 12400, "7 Tage · 12.400 Bilder"],
    [3 * 3600, 1, "3 Stunden · 1 Bild"],
    [null, 100, "100 Bilder"],
  ])("%s s and %s frames read %s", (seconds, count, text) => {
    const scene = makeScene({ real_duration_s: seconds, frame_count: count });
    expect(sceneFacts(scene)).toBe(text);
  });

  it.each([
    [0, "1 Sekunde"],
    [90, "90 Sekunden"],
    [150, "3 Minuten"],
    [86400, "24 Stunden"],
    [2 * 86400, "2 Tage"],
  ])("says %s s like the display: %s", (seconds, text) => {
    expect(formatSpan(seconds)).toBe(text);
  });

  it("tells a scene recreated under the same id by its thumbnail URL", () => {
    const old = makeScene({ first_wall: "2026-11-01T08:00:00+01:00" });
    const recreated = makeScene({ first_wall: "2026-12-01T08:00:00+01:00" });

    expect(thumbUrl(old, 0, 160)).not.toBe(thumbUrl(recreated, 0, 160));
  });

  it("moves one id and keeps the others in order", () => {
    expect(moved(["live", "a", "b", "c"], 3, 2)).toEqual([
      "live",
      "a",
      "c",
      "b",
    ]);
  });
});
