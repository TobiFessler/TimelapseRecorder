import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Provider } from "react-redux";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { makeStore } from "@/app/store";
import type { SceneSummary } from "@/shared/api/generated";
import { makeScene } from "@/test/scenes";
import { fakeServer, json } from "@/test/server";
import { ScenesPage } from "./ScenesPage";

const SCENES = [
  makeScene({ id: "live", title: "Bühne", live: true }),
  makeScene({ id: "a", title: "A" }),
  makeScene({ id: "b", title: "B", hidden: true }),
  makeScene({ id: "c", title: "C" }),
];

/** The page over these scenes; returns the changes it sends. */
function renderPage(scenes: SceneSummary[] = SCENES) {
  const requests = fakeServer((request) =>
    request.method === "GET"
      ? json(scenes)
      : new Response(null, { status: 204 }),
  );
  render(
    <Provider store={makeStore()}>
      <MemoryRouter>
        <ScenesPage />
      </MemoryRouter>
    </Provider>,
  );
  const changes = () => requests.filter(({ method }) => method !== "GET");
  return { user: userEvent.setup(), changes };
}

function card(title: string) {
  return screen.getByText(title).closest("li") as HTMLElement;
}

describe("scenes page", () => {
  it("sends the whole new order, live and hidden scenes included", async () => {
    const { user, changes } = renderPage();

    await user.click(
      await screen.findByRole("button", { name: "„C“ nach oben" }),
    );

    await waitFor(() => expect(changes()).toHaveLength(1));
    const [request] = changes();
    expect([request.method, new URL(request.url).pathname]).toEqual([
      "PUT",
      "/api/scenes/order",
    ]);
    expect(await request.json()).toEqual({ ids: ["live", "a", "c", "b"] });
  });

  it("moves a scene down", async () => {
    const { user, changes } = renderPage();

    await user.click(
      await screen.findByRole("button", { name: "„A“ nach unten" }),
    );

    await waitFor(() => expect(changes()).toHaveLength(1));
    expect(await changes()[0].json()).toEqual({
      ids: ["live", "b", "a", "c"],
    });
  });

  it("L1: the live scene cannot move and nothing moves above it", async () => {
    renderPage();

    await screen.findByText("Bühne");
    expect(within(card("Bühne")).queryAllByRole("button")).toEqual([]);
    expect(
      screen.getByRole("button", { name: "„A“ nach oben" }),
    ).toHaveProperty("disabled", true);
    expect(
      screen.getByRole("button", { name: "„C“ nach unten" }),
    ).toHaveProperty("disabled", true);
  });

  it("S11: marks a hidden scene and only that one", async () => {
    renderPage();

    await screen.findByText("Bühne");
    expect(within(card("B")).queryByText("ausgeblendet")).not.toBeNull();
    expect(screen.getAllByText("ausgeblendet")).toHaveLength(1);
  });

  it("shows the newest frame as a lazy thumbnail", async () => {
    renderPage([makeScene({ id: "garten", thumb_index: 99 })]);

    await screen.findByText("Garten");
    const image = card("Garten").querySelector("img")!;
    expect(image.getAttribute("src")).toBe(
      "/api/scenes/garten/frames/99/thumb?w=160&v=1793516400000",
    );
    expect(image.getAttribute("loading")).toBe("lazy");
  });
});
