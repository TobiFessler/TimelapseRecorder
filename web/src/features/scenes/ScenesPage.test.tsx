import { render, screen, within } from "@testing-library/react";
import { Provider } from "react-redux";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { makeStore } from "@/app/store";
import type { SceneSummary } from "@/shared/api/generated";
import { makeScene } from "@/test/scenes";
import { fakeServer, json } from "@/test/server";
import { makeStatus } from "@/test/status";
import { ScenesPage } from "./ScenesPage";

const SCENES = [
  makeScene({ id: "live", title: "Bühne", live: true }),
  makeScene({ id: "a", title: "A" }),
  makeScene({ id: "b", title: "B", hidden: true }),
  makeScene({ id: "c", title: "C" }),
];

// Moving itself is tested in useMoveScene.test.tsx and format.test.ts:
// jsdom has no layout, which dragging needs.

/** The page over these scenes and a recorder that records. */
function renderPage(scenes: SceneSummary[] = SCENES) {
  fakeServer((request) =>
    new URL(request.url).pathname === "/api/status"
      ? json(makeStatus({ live_scene_id: "live", live_scene_title: "Bühne" }))
      : json(scenes),
  );
  render(
    <Provider store={makeStore()}>
      <MemoryRouter>
        <ScenesPage />
      </MemoryRouter>
    </Provider>,
  );
}

function card(title: string) {
  return screen.getByText(title).closest("li") as HTMLElement;
}

describe("scenes page", () => {
  it("L1: the recording card holds the live slot above the scenes", async () => {
    renderPage();

    await screen.findByText("Bühne");
    const recording = screen.getByRole("region", { name: "Aufnahme" });
    const list = screen.getByRole("list");
    expect(
      recording.compareDocumentPosition(list) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(within(recording).queryByText("Bühne")).not.toBeNull();
    // The card stands for the live scene: it has no row of its own.
    expect(within(list).queryByText("Bühne")).toBeNull();
  });

  it("gives every scene a drag handle named after it, hidden ones too", async () => {
    renderPage();

    await screen.findByText("Bühne");
    for (const title of ["A", "B", "C"]) {
      const handle = within(card(title)).getByRole("button", {
        name: `„${title}“ verschieben`,
      });
      expect(handle.getAttribute("aria-disabled")).toBe("false");
    }
  });

  it("L1: the live scene has no handle", async () => {
    renderPage();

    await screen.findByText("Bühne");
    expect(
      screen.queryByRole("button", { name: "„Bühne“ verschieben" }),
    ).toBeNull();
    expect(
      screen.getAllByRole("button", { name: /verschieben$/ }),
    ).toHaveLength(3);
  });

  it("keeps the handle out of the link to the scene", async () => {
    renderPage();

    const link = (await screen.findByText("A")).closest("a")!;
    expect(link.getAttribute("href")).toBe("/szenen/a");
    expect(within(link).queryAllByRole("button")).toEqual([]);
  });

  it("S11: marks a hidden scene and only that one", async () => {
    renderPage();

    await screen.findByText("Bühne");
    expect(within(card("B")).queryByText("ausgeblendet")).not.toBeNull();
    expect(screen.getAllByText("ausgeblendet")).toHaveLength(1);
  });

  it("shows the newest frame as a lazy thumbnail", async () => {
    renderPage([makeScene({ id: "garten", title: "Wiese", thumb_index: 99 })]);

    await screen.findByText("Wiese");
    const image = card("Wiese").querySelector("img")!;
    expect(image.getAttribute("src")).toBe(
      "/api/scenes/garten/frames/99/thumb?w=160&v=1793516400000",
    );
    expect(image.getAttribute("loading")).toBe("lazy");
  });
});
