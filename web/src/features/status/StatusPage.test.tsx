import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import type { Status } from "@/shared/api/generated";
import { makeStatus } from "@/test/status";
import { StatusView } from "./StatusPage";

function renderView(status: Status) {
  render(
    <MemoryRouter>
      <StatusView status={status} />
    </MemoryRouter>,
  );
}

/** The recorder row, a link to the scenes page. */
function recorderRow() {
  return screen.getByText("Recorder").closest("a") as HTMLElement;
}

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
    renderView(makeStatus({ state, reporting }));

    expect(
      screen.queryByText(text, { selector: "[data-slot=badge]" }),
    ).not.toBeNull();
  });

  it("sums the recorder up in one row that leads to the scenes", () => {
    renderView(makeStatus());

    expect(recorderRow().getAttribute("href")).toBe("/szenen");
    expect(recorderRow().textContent).toContain("letzte Aufnahme vor 12 s");
    // Scene, interval and controls are on the scenes page.
    expect(screen.queryByText("Garten")).toBeNull();
    expect(screen.queryAllByRole("button")).toEqual([]);
  });

  it.each([
    [{ live_scene_id: null, live_scene_title: null }, "keine Live-Szene"],
    [{ last_capture_age_s: null }, "noch keine Aufnahme"],
  ])("without a capture to date the row says so (%j)", (recorder, text) => {
    renderView(makeStatus(recorder));

    expect(recorderRow().textContent).toContain(text);
  });

  it("shows the forecast", () => {
    renderView(makeStatus());

    expect(screen.queryByText("reicht noch für 4 Tage")).not.toBeNull();
  });
});
