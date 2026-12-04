import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Provider } from "react-redux";
import { MemoryRouter, Route, Routes } from "react-router";
import { Toaster } from "sonner";
import { describe, expect, it } from "vitest";
import { makeStore } from "@/app/store";
import { startEvents } from "@/shared/api/events";
import type { RecorderStatus, SceneSummary } from "@/shared/api/generated";
import { FakeEventSource } from "@/test/events";
import { makeScene } from "@/test/scenes";
import { fakeServer, json } from "@/test/server";
import { makeStatus } from "@/test/status";
import { RecordingCard } from "./RecordingCard";

const LIVE = makeScene({
  id: "2026-12-01-garten",
  title: "Garten",
  description: "Im Herbst",
  live: true,
  frame_count: 2400,
  real_duration_s: 3 * 86400,
});

const NONE: Partial<RecorderStatus> = {
  state: "no_live_scene",
  live_scene_id: null,
  live_scene_title: null,
  interval_s: null,
};

/** How many toasts say that another phone ended the recording. */
const elsewhere = () =>
  screen.queryAllByText("Die Aufnahme wurde anderswo beendet.").length;

const PREVIEW = {
  available: false,
  age_s: null,
  recorder_state: null,
  reporting: false,
  preview_active: false,
  preview_index: null,
};

/**
 * The card over this recorder and scene list, on the scenes page with a
 * route to a scene's page; returns what it sends besides reading, and
 * `emit` for a new recorder status from the event stream. With scenes
 * null the list never comes in.
 */
function renderCard(
  recorder: Partial<RecorderStatus> = {},
  scenes: SceneSummary[] | null = [LIVE],
  // A change is answered once this is through, with what it brings or OK.
  answered: Promise<Response | void> = Promise.resolve(),
) {
  const requests = fakeServer((request) => {
    const path = new URL(request.url).pathname;
    if (path === "/api/status") return json(makeStatus(recorder));
    if (path === "/api/scenes") {
      return scenes === null ? new Promise(() => {}) : json(scenes);
    }
    if (path === "/api/camera/preview") return json(PREVIEW);
    return answered.then((answer) => answer ?? json({ id: LIVE.id }));
  });
  const store = makeStore();
  const stream = new FakeEventSource();
  startEvents(store.dispatch, () => stream as unknown as EventSource);
  const emit = (next: Partial<RecorderStatus>) =>
    act(() => stream.emit("status", makeStatus(next)));
  render(
    <Provider store={store}>
      <MemoryRouter initialEntries={["/szenen"]}>
        <Routes>
          <Route path="/szenen" element={<RecordingCard />} />
          <Route path="/szenen/:id" element={<p>Szenenseite</p>} />
        </Routes>
      </MemoryRouter>
      <Toaster />
    </Provider>,
  );
  const path = (request: Request) => new URL(request.url).pathname;
  // The preview is asked for by POST too, but changes nothing.
  const sent = () =>
    requests.filter(
      (request) =>
        request.method !== "GET" && path(request) !== "/api/camera/preview",
    );
  const previews = () =>
    requests.filter((request) => path(request) === "/api/camera/preview");
  return { user: userEvent.setup(), sent, path, previews, emit };
}

/** The toast with this text; toasts of earlier tests may still be up. */
async function findToast(text: string): Promise<HTMLElement> {
  const found = await screen.findByText(text);
  return found.closest("[data-sonner-toast]") as HTMLElement;
}

/** The toasts with this text that are up now. */
const toasts = (text: string) => screen.queryAllByText(text);

/** The toast with this text that is not among `before`. */
async function newToast(
  text: string,
  before: HTMLElement[],
): Promise<HTMLElement> {
  let found: HTMLElement | undefined;
  await waitFor(() => {
    found = toasts(text).find((element) => !before.includes(element));
    expect(found).toBeDefined();
  });
  return found!.closest("[data-sonner-toast]") as HTMLElement;
}

/** The card's buttons by name, in order. */
function buttons(): string[] {
  const card = screen.getByRole("region", { name: "Aufnahme" });
  return within(card)
    .getAllByRole("button")
    .map((button) => button.getAttribute("aria-label") ?? button.textContent!);
}

/**
 * The open sheet holds the focus itself, not a field: on a phone a focused
 * field would bring up the keyboard before anyone tapped it.
 */
function expectSheetFocused() {
  const active = document.activeElement;
  expect(active).not.toBeInstanceOf(HTMLInputElement);
  expect(active).not.toBeInstanceOf(HTMLTextAreaElement);
  expect(active).toBe(screen.getByRole("dialog"));
}

describe("recording card", () => {
  it("Läuft: scene, live since, frames and interval; pause and end", async () => {
    renderCard();

    expect(await screen.findByText("Live · seit 3 Tagen")).not.toBeNull();
    expect(
      screen.getByRole("link", { name: /Garten/ }).getAttribute("href"),
    ).toBe("/szenen/2026-12-01-garten");
    expect(screen.getByText("2.400 Bilder · alle 30 s")).not.toBeNull();
    expect(buttons()).toEqual(["Intervall ändern", "Pausieren", "Beenden"]);
  });

  it("Pausiert: says so and resumes instead of pausing", async () => {
    renderCard({ state: "paused", paused: true });

    expect(await screen.findByText("Pausiert")).not.toBeNull();
    expect(screen.queryByText(/^Live/)).toBeNull();
    expect(buttons()).toEqual(["Intervall ändern", "Fortsetzen", "Beenden"]);
  });

  it("Keine Aufnahme: offers only a new recording", async () => {
    renderCard(NONE, []);

    expect(await screen.findByText("Keine Aufnahme läuft")).not.toBeNull();
    expect(buttons()).toEqual(["Neue Aufnahme"]);
  });

  it("shows the last error and a recorder that does not answer", async () => {
    renderCard({
      reporting: false,
      last_error: "camera: timeout",
      last_error_at: "2026-12-03T14:05:00+01:00",
    });

    expect(await screen.findByText("camera: timeout")).not.toBeNull();
    expect(screen.getByText("Recorder antwortet nicht")).not.toBeNull();
  });

  it.each([
    [false, "Pausieren", "/api/recording/pause"],
    [true, "Fortsetzen", "/api/recording/resume"],
  ])("paused %s: %s calls %s", async (paused, name, endpoint) => {
    const { user, sent, path } = renderCard({ paused });

    await user.click(await screen.findByRole("button", { name }));

    await waitFor(() => expect(sent()).toHaveLength(1));
    expect([sent()[0].method, path(sent()[0])]).toEqual(["POST", endpoint]);
  });

  it("keeps the focus on the button from Pausieren to Fortsetzen", async () => {
    let answer = () => {};
    const answered = new Promise<void>((resolve) => (answer = resolve));
    const { user, sent, emit } = renderCard({}, [LIVE], answered);

    const button = await screen.findByRole("button", { name: "Pausieren" });
    await user.click(button);
    await waitFor(() => expect(sent()).toHaveLength(1));
    // Busy, but not disabled: a disabled button would lose the focus.
    expect(button.getAttribute("aria-disabled")).toBe("true");
    expect(button.hasAttribute("disabled")).toBe(false);
    expect(document.activeElement).toBe(button);
    await user.click(button);
    expect(sent()).toHaveLength(1);
    await emit({ paused: true });
    answer();

    const resume = await screen.findByRole("button", { name: "Fortsetzen" });
    expect(document.activeElement).toBe(resume);
    await waitFor(() =>
      expect(resume.getAttribute("aria-disabled")).toBe("false"),
    );
  });

  it("retimes from the pencil next to the interval", async () => {
    const { user } = renderCard();

    await user.click(
      await screen.findByRole("button", { name: "Intervall ändern" }),
    );

    expect(screen.getByRole("dialog").textContent).toContain("Bisher 30 s.");
    expectSheetFocused();
  });
});

describe("ending a recording", () => {
  async function openSheet() {
    const page = renderCard();
    await screen.findByText("Live · seit 3 Tagen");
    await page.user.click(screen.getByRole("button", { name: "Beenden" }));
    return page;
  }

  it("opens with the focus on the sheet, not in the title", async () => {
    await openSheet();

    expectSheetFocused();
  });

  it("asks first, with what was recorded and the fields filled in", async () => {
    const { sent } = await openSheet();

    const sheet = screen.getByRole("dialog", { name: "Aufnahme beenden" });
    expect(sheet.textContent).toContain("3 Tage · 2.400 Bilder");
    expect(screen.getByLabelText<HTMLInputElement>("Titel").value).toBe(
      "Garten",
    );
    expect(screen.getByLabelText<HTMLInputElement>("Beschreibung").value).toBe(
      "Im Herbst",
    );
    const toggle = screen.getByRole("switch", {
      name: "In der Wiedergabe zeigen",
    });
    expect(toggle.getAttribute("aria-checked")).toBe("true");
    expect(sent()).toEqual([]);
  });

  it("sends title, description and hidden in one request", async () => {
    const { user, sent, path } = await openSheet();

    const title = screen.getByLabelText("Titel");
    await user.clear(title);
    await user.type(title, "Garten im Herbst");
    await user.clear(screen.getByLabelText("Beschreibung"));
    await user.type(screen.getByLabelText("Beschreibung"), "Laub");
    await user.click(screen.getByText("In der Wiedergabe zeigen"));
    await user.click(
      screen.getByRole("button", { name: "Beenden und speichern" }),
    );

    await waitFor(() => expect(sent()).toHaveLength(1));
    expect([sent()[0].method, path(sent()[0])]).toEqual([
      "POST",
      "/api/recording/stop",
    ]);
    expect(await sent()[0].json()).toEqual({
      scene: LIVE.id,
      title: "Garten im Herbst",
      description: "Laub",
      hidden: true,
    });
    expect(
      await screen.findByText(
        "„Garten im Herbst“ ist gespeichert und ausgeblendet.",
      ),
    ).not.toBeNull();
  });

  it("L11: the toast names the new place and opens the scene", async () => {
    const { user, sent } = await openSheet();

    await user.click(
      screen.getByRole("button", { name: "Beenden und speichern" }),
    );

    const toast = await findToast("„Garten“ ist jetzt Szene 1.");
    // Untouched fields stay as stored.
    expect(await sent()[0].json()).toEqual({ scene: LIVE.id });
    await user.click(within(toast).getByRole("button", { name: "Öffnen" }));
    expect(await screen.findByText("Szenenseite")).not.toBeNull();
  });

  it("sends only the changed title while the list is not in", async () => {
    const { user, sent } = renderCard({}, null);
    await user.click(await screen.findByRole("button", { name: "Beenden" }));

    const title = screen.getByLabelText("Titel");
    expect((title as HTMLInputElement).value).toBe("Garten");
    await user.clear(title);
    await user.type(title, "Teich");
    await user.click(
      screen.getByRole("button", { name: "Beenden und speichern" }),
    );

    await waitFor(() => expect(sent()).toHaveLength(1));
    expect(await sent()[0].json()).toEqual({ title: "Teich", scene: LIVE.id });
  });

  it.each([
    [12, "„Garten“ ist jetzt Szene 1.", ["Öffnen"]],
    // No frame since the recorder took the scene up: perhaps none at all.
    [null, "„Garten“ ist beendet.", []],
  ])(
    "while the list is not in, a capture %s s ago tells the toast",
    async (age, text, actions) => {
      const { user } = renderCard({ last_capture_age_s: age }, null);
      await user.click(await screen.findByRole("button", { name: "Beenden" }));
      const before = toasts(text);

      await user.click(
        screen.getByRole("button", { name: "Beenden und speichern" }),
      );

      const toast = await newToast(text, before);
      expect(
        within(toast)
          .queryAllByRole("button")
          .map(({ textContent }) => textContent)
          .filter((label) => label !== ""),
      ).toEqual(actions);
    },
  );

  it("sends once and keeps the focus while busy and after a 409", async () => {
    let answer: (response: Response) => void = () => {};
    const answered = new Promise<Response>((resolve) => (answer = resolve));
    const { user, sent } = renderCard({}, [LIVE], answered);
    await user.click(await screen.findByRole("button", { name: "Beenden" }));
    const submit = screen.getByRole("button", {
      name: "Beenden und speichern",
    });

    await user.click(submit);
    await waitFor(() => expect(sent()).toHaveLength(1));
    expect(submit.getAttribute("aria-disabled")).toBe("true");
    expect(submit.hasAttribute("disabled")).toBe(false);
    await user.click(submit);
    await user.keyboard("{Enter}");
    expect(sent()).toHaveLength(1);
    expect(document.activeElement).toBe(submit);
    answer(json({ detail: "Diese Szene nimmt nicht mehr auf." }, 409));

    expect(
      await screen.findByText("Diese Szene nimmt nicht mehr auf."),
    ).not.toBeNull();
    await waitFor(() =>
      expect(submit.getAttribute("aria-disabled")).toBe("false"),
    );
    expect(document.activeElement).toBe(submit);
    expect(screen.getByRole("dialog")).not.toBeNull();
  });

  it("a scene without frames: says so, with nothing to open", async () => {
    const { user } = renderCard({}, [{ ...LIVE, frame_count: 0 }]);
    await user.click(await screen.findByRole("button", { name: "Beenden" }));

    await user.click(
      screen.getByRole("button", { name: "Beenden und speichern" }),
    );

    const toast = await findToast("„Garten“ ist ohne Bilder beendet.");
    expect(within(toast).queryByRole("button")).toBeNull();
  });

  it.each([
    ["before", false],
    ["after", true],
  ])(
    "focuses Neue Aufnahme once the stop is through (answer %s the event)",
    async (_, eventFirst) => {
      let answer = () => {};
      const answered = new Promise<void>((resolve) => (answer = resolve));
      const { user, sent, emit } = renderCard({}, [LIVE], answered);
      await user.click(await screen.findByRole("button", { name: "Beenden" }));
      const before = elsewhere();

      await user.click(
        screen.getByRole("button", { name: "Beenden und speichern" }),
      );
      await waitFor(() => expect(sent()).toHaveLength(1));
      if (eventFirst) {
        await emit(NONE);
        await screen.findByText("Keine Aufnahme läuft");
        answer();
      } else {
        const toastsBefore = toasts("„Garten“ ist jetzt Szene 1.");
        answer();
        await newToast("„Garten“ ist jetzt Szene 1.", toastsBefore);
        await emit(NONE);
      }

      await waitFor(() =>
        expect(document.activeElement).toBe(
          screen.getByRole("button", { name: "Neue Aufnahme" }),
        ),
      );
      // This phone ended it.
      expect(elsewhere()).toBe(before);
    },
  );

  it("an answer before the event: a later scene does not take the focus", async () => {
    let answer = () => {};
    const answered = new Promise<void>((resolve) => (answer = resolve));
    const { user, sent, emit } = renderCard({}, [LIVE], answered);
    await user.click(await screen.findByRole("button", { name: "Beenden" }));
    await user.click(
      screen.getByRole("button", { name: "Beenden und speichern" }),
    );
    await waitFor(() => expect(sent()).toHaveLength(1));
    const before = toasts("„Garten“ ist jetzt Szene 1.");

    // The answer comes while the card still shows the scene; then another
    // phone starts and, much later, ends another one.
    answer();
    await newToast("„Garten“ ist jetzt Szene 1.", before);
    await emit({ live_scene_id: "teich", live_scene_title: "Teich" });
    await screen.findByText("Teich");
    const focused = document.activeElement;
    await emit(NONE);
    await screen.findByText("Keine Aufnahme läuft");

    const start = screen.getByRole("button", { name: "Neue Aufnahme" });
    expect(document.activeElement).not.toBe(start);
    expect(document.activeElement).toBe(focused);
  });

  it.each([
    ["ends", NONE],
    ["changes", { live_scene_id: "teich", live_scene_title: "Teich" }],
  ])(
    "the live scene %s elsewhere: the sheet closes and says so",
    async (_, next) => {
      const { emit, sent } = await openSheet();
      const before = elsewhere();

      await emit(next);

      await waitFor(() => expect(elsewhere()).toBe(before + 1));
      expect(screen.queryByRole("dialog")).toBeNull();
      expect(sent()).toEqual([]);
    },
  );

  it("sends nothing when cancelled", async () => {
    const { user, sent } = await openSheet();

    await user.click(screen.getByRole("button", { name: "Abbrechen" }));

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(sent()).toEqual([]);
  });
});

describe("a new recording", () => {
  async function openSheet() {
    const page = renderCard(NONE, []);
    await page.user.click(
      await screen.findByRole("button", { name: "Neue Aufnahme" }),
    );
    return page;
  }

  /** The start request's body, once it is sent. */
  async function started(sent: () => Request[]) {
    await waitFor(() => expect(sent()).toHaveLength(1));
    return sent()[0].json();
  }

  it("opens with the focus on the sheet, not in a field", async () => {
    await openSheet();

    expectSheetFocused();
  });

  it("sends title, description and the chosen chip's interval", async () => {
    const { user, sent, path } = await openSheet();

    await user.type(screen.getByLabelText("Titel"), "Bühne");
    await user.type(screen.getByLabelText("Beschreibung"), "Aufbau");
    await user.click(screen.getByRole("button", { name: "5 min" }));
    await user.click(screen.getByRole("button", { name: "Aufnahme starten" }));

    expect(await started(sent)).toEqual({
      title: "Bühne",
      description: "Aufbau",
      interval_s: 300,
    });
    expect(path(sent()[0])).toBe("/api/recording");
  });

  it("offers 10 s, 30 s, 1 min, 5 min and Eigenes; 30 s at first", async () => {
    await openSheet();

    const chips = screen.getByRole("group", { name: "Intervall" });
    expect(
      within(chips)
        .getAllByRole("button")
        .map(({ textContent }) => textContent),
    ).toEqual(["10 s", "30 s", "1 min", "5 min", "Eigenes"]);
    expect(
      within(chips).getByRole("button", { pressed: true }).textContent,
    ).toBe("30 s");
    expect(screen.queryByLabelText("Eigenes Intervall")).toBeNull();
  });

  it("Eigenes takes the typed interval", async () => {
    const { user, sent } = await openSheet();

    await user.type(screen.getByLabelText("Titel"), "Bühne");
    await user.click(screen.getByRole("button", { name: "Eigenes" }));
    const amount = screen.getByLabelText("Eigenes Intervall");
    await user.clear(amount);
    await user.type(amount, "2");
    await user.click(screen.getByRole("button", { name: "Minuten" }));
    await user.click(screen.getByRole("button", { name: "Aufnahme starten" }));

    expect((await started(sent)).interval_s).toBe(120);
  });

  it("asks for the camera picture only while the sheet is open", async () => {
    const { user, previews } = renderCard(NONE, []);

    const start = await screen.findByRole("button", { name: "Neue Aufnahme" });
    expect(previews()).toEqual([]);

    await user.click(start);
    await waitFor(() => expect(previews().length).toBeGreaterThan(0));
    expect(
      await screen.findByText(
        "Der Recorder läuft nicht, deshalb gibt es kein Kamerabild.",
      ),
    ).not.toBeNull();
  });

  it.each([
    ["Schließen", "click"],
    ["Escape", "key"],
  ])(
    "asks for no camera picture after the sheet is closed (%s)",
    async (name, how) => {
      const { user, previews } = await openSheet();
      await waitFor(() => expect(previews().length).toBeGreaterThan(0));

      if (how === "key") await user.keyboard("{Escape}");
      else await user.click(screen.getByRole("button", { name }));
      await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
      const before = previews().length;
      await act(() => new Promise((resolve) => setTimeout(resolve, 1500)));

      expect(previews()).toHaveLength(before);
    },
  );

  it("focuses Pausieren once the recording runs", async () => {
    const { user, sent, emit } = await openSheet();

    await user.type(screen.getByLabelText("Titel"), "Bühne");
    await user.click(screen.getByRole("button", { name: "Aufnahme starten" }));
    await waitFor(() => expect(sent()).toHaveLength(1));
    await emit({});

    await waitFor(() =>
      expect(document.activeElement).toBe(
        screen.getByRole("button", { name: "Pausieren" }),
      ),
    );
  });

  it("shows the server's error for the title at that field", async () => {
    const msg = "Der Titel muss 1 bis 80 Zeichen lang sein.";
    const { user } = renderCard(NONE, []);
    await screen.findByRole("button", { name: "Neue Aufnahme" });
    // From here on the server refuses the start.
    fakeServer((request) => {
      const path = new URL(request.url).pathname;
      if (path === "/api/status") return json(makeStatus(NONE));
      if (path === "/api/scenes") return json([]);
      if (path === "/api/camera/preview") return json(PREVIEW);
      return json(
        { detail: [{ type: "x", loc: ["body", "title"], msg }] },
        422,
      );
    });
    await user.click(
      await screen.findByRole("button", { name: "Neue Aufnahme" }),
    );
    await user.click(screen.getByRole("button", { name: "Aufnahme starten" }));

    const input = screen.getByLabelText("Titel");
    await waitFor(() =>
      expect(input.getAttribute("aria-invalid")).toBe("true"),
    );
    const described = input.getAttribute("aria-describedby") ?? "";
    expect(document.getElementById(described)?.textContent).toBe(msg);
  });
});
