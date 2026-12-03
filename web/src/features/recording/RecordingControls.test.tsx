import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Provider } from "react-redux";
import { describe, expect, it } from "vitest";
import { makeStore } from "@/app/store";
import type { RecorderStatus } from "@/shared/api/generated";
import { fakeServer, json } from "@/test/server";
import { makeStatus } from "@/test/status";
import { RecordingControls } from "./RecordingControls";

function renderControls(recorder: Partial<RecorderStatus> = {}) {
  render(
    <Provider store={makeStore()}>
      <RecordingControls recorder={makeStatus(recorder).recorder} />
    </Provider>,
  );
  return userEvent.setup();
}

describe("recording controls", () => {
  it("offers start and stop side by side; retiming sits at the interval", () => {
    renderControls();

    expect(
      screen.getAllByRole("button").map(({ textContent }) => textContent),
    ).toEqual(["Neue Aufnahme", "Aufnahme beenden"]);
    expect(
      screen.queryByRole("button", { name: "Intervall ändern" }),
    ).toBeNull();
  });

  it("sends the stop only after it is confirmed (decision 16)", async () => {
    const requests = fakeServer(() => json({ id: "2026-12-01-garten" }));
    const user = renderControls();

    await user.click(screen.getByRole("button", { name: "Aufnahme beenden" }));

    expect(screen.getByRole("alertdialog").textContent).toContain("„Garten“");
    expect(requests).toEqual([]);

    await user.click(screen.getByRole("button", { name: "Beenden" }));

    await waitFor(() => expect(requests).toHaveLength(1));
    expect([requests[0].method, new URL(requests[0].url).pathname]).toEqual([
      "POST",
      "/api/recording/stop",
    ]);
  });

  it("sends nothing when the stop is cancelled", async () => {
    const requests = fakeServer(() => json({ id: "2026-12-01-garten" }));
    const user = renderControls();

    await user.click(screen.getByRole("button", { name: "Aufnahme beenden" }));
    await user.click(screen.getByRole("button", { name: "Abbrechen" }));

    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(requests).toEqual([]);
  });

  it("L1: starting says which running scene it ends", async () => {
    const user = renderControls({ live_scene_title: "Garten" });

    await user.click(screen.getByRole("button", { name: "Neue Aufnahme" }));

    expect(
      screen.queryByText("Die laufende Aufnahme „Garten“ wird dabei beendet."),
    ).not.toBeNull();
  });

  it.each([
    ["Titel", "title", "Der Titel muss 1 bis 80 Zeichen lang sein."],
    [
      "Intervall",
      "interval_s",
      "Das Intervall muss zwischen 1 s und 24 h liegen.",
    ],
  ])(
    "shows the server's error for %s at that field",
    async (label, field, msg) => {
      fakeServer(() =>
        json({ detail: [{ type: "invalid", loc: ["body", field], msg }] }, 422),
      );
      const user = renderControls();

      await user.click(screen.getByRole("button", { name: "Neue Aufnahme" }));
      await user.click(
        screen.getByRole("button", { name: "Aufnahme starten" }),
      );

      const input = screen.getByLabelText(label);
      await waitFor(() =>
        expect(input.getAttribute("aria-invalid")).toBe("true"),
      );
      const described = input.getAttribute("aria-describedby") ?? "";
      expect(document.getElementById(described)?.textContent).toBe(msg);
    },
  );
});
