import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { makeStatus } from "@/test/status";
import { StatusView } from "./StatusPage";

describe("status page", () => {
  it.each([
    ["recording", true, "Nimmt auf"],
    ["no_live_scene", true, "Keine Aufnahme"],
    ["disk_low", true, "Speicher voll"],
    ["disk_error", true, "Speicher unlesbar"],
    ["camera_error", true, "Kamerafehler"],
    ["write_error", true, "Schreibfehler"],
    ["error", true, "Fehler"],
    ["stopped", true, "Beendet"],
    // A clean exit stops rewriting the file; it is not a hang.
    ["stopped", false, "Beendet"],
    ["recording", false, "Recorder antwortet nicht"],
    [null, false, "Recorder antwortet nicht"],
    [null, true, "Unbekannt"],
    // A newer recorder's state is shown as it is.
    ["warming_up", true, "warming_up"],
  ])("state %s, reporting %s shows %s", (state, reporting, text) => {
    render(<StatusView status={makeStatus({ state, reporting })} />);

    expect(
      screen.queryByText(text, { selector: "[data-slot=badge]" }),
    ).not.toBeNull();
  });

  it("shows the live scene, the last capture and the forecast", () => {
    render(<StatusView status={makeStatus()} />);

    expect(screen.queryByText("Garten")).not.toBeNull();
    expect(screen.queryByText("vor 12 s")).not.toBeNull();
    expect(screen.queryByText("reicht noch für 4 Tage")).not.toBeNull();
  });

  it("shows the last error with its text", () => {
    const status = makeStatus({
      last_error: "camera: timeout",
      last_error_at: "2026-12-03T14:05:00+01:00",
    });

    render(<StatusView status={status} />);

    expect(screen.queryByText("camera: timeout")).not.toBeNull();
  });
});
