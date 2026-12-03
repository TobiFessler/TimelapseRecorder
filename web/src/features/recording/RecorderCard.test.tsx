import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Provider } from "react-redux";
import { describe, expect, it } from "vitest";
import { makeStore } from "@/app/store";
import type { RecorderStatus } from "@/shared/api/generated";
import { fakeServer, json } from "@/test/server";
import { makeStatus } from "@/test/status";
import { RecorderCard } from "./RecorderCard";

function renderCard(recorder: Partial<RecorderStatus> = {}) {
  fakeServer(() => json(makeStatus(recorder)));
  render(
    <Provider store={makeStore()}>
      <RecorderCard />
    </Provider>,
  );
  return userEvent.setup();
}

/** The value of a row of the card's list. */
function row(term: string) {
  return screen.getByText(term).nextElementSibling as HTMLElement;
}

describe("recorder card", () => {
  it("shows state, live scene, interval and last capture", async () => {
    renderCard();

    expect(await screen.findByText("Nimmt auf")).not.toBeNull();
    expect(row("Szene").textContent).toBe("Garten");
    expect(row("Intervall").textContent).toBe("30 s");
    expect(row("Letzte Aufnahme").textContent).toBe("vor 12 s");
  });

  it("shows the last error with its text", async () => {
    renderCard({
      last_error: "camera: timeout",
      last_error_at: "2026-12-03T14:05:00+01:00",
    });

    expect(await screen.findByText("camera: timeout")).not.toBeNull();
  });

  it("retimes from the pencil next to the interval", async () => {
    const user = renderCard();

    await screen.findByText("Nimmt auf");
    const pencil = within(row("Intervall")).getByRole("button", {
      name: "Intervall ändern",
    });
    await user.click(pencil);

    expect(screen.getByRole("dialog").textContent).toContain("Bisher 30 s.");
  });

  it("offers only a new recording without a live scene", async () => {
    renderCard({
      state: "no_live_scene",
      live_scene_id: null,
      live_scene_title: null,
      interval_s: null,
    });

    await screen.findByText("Keine Aufnahme");
    expect(
      screen.getAllByRole("button").map(({ textContent }) => textContent),
    ).toEqual(["Neue Aufnahme"]);
  });
});
