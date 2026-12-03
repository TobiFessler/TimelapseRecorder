"""Spec sections 5, 5a, 6, 7 (E1, E6), 8 and Z14/Z15: the director's View."""

import dataclasses
from datetime import datetime

import pytest

from zeitmaschine.director import (
    BUMP_FLASH,
    OVERLAY_FADE,
    PREVIEW_DIM,
    PREVIEW_FADE,
    SERVICE_TIMEOUT,
    Director,
    FrameTime,
    SceneInfo,
)
from zeitmaschine.events import Button, ButtonEvent, RawEvent
from zeitmaschine.input_gate import InputGate
from zeitmaschine.params import Params
from zeitmaschine.view import (
    PreviewCard,
    Symbol,
    duration_text,
    live_text,
    position_text,
    time_label,
)

P = Params()
FPS = P.grund_fps
V = P.vorschau_dauer
ENDE = P.ende_halten
NACHLAUF = P.overlay_nachlauf
TIMEOUT = P.inaktiv_timeout
HALTEN = P.service_halten
DAY = 86400.0
BACK = Button.BACK
PLAY = Button.PLAY
FORWARD = Button.FORWARD
PREV = Button.PREV
NEXT = Button.NEXT
# Long enough that no test reaches its end by accident.
LONG = 100_000


def scene(  # pylint: disable=too-many-arguments
    scene_id,
    frames=LONG,
    *,
    title=None,
    description=None,
    live=False,
    fresh=False,
    real=None,
):
    """A scene as the catalog would report it."""
    return SceneInfo(
        id=scene_id,
        title=title or scene_id.upper(),
        description=description,
        frame_count=frames,
        is_live=live,
        live_fresh=fresh,
        real_duration_s=real,
    )


class FakeCatalog:
    """In-memory catalog; tests change scene_list and times directly."""

    def __init__(self, scenes=(), times=None):
        self.scene_list = list(scenes)
        self.times = times or {}

    def scenes(self):
        """The current scene list."""
        return self.scene_list

    def frame_time(self, scene_id, index):
        """Time info of a frame, if the test set one."""
        return self.times.get((scene_id, index))


def make(*scenes, times=None):
    """A director over the scenes, started at t=0."""
    catalog = FakeCatalog(scenes, times)
    director = Director(catalog, P, InputGate(P))
    director.update(0.0)
    return director, catalog


def press(director, button, t):
    """A clean press."""
    director.handle(ButtonEvent(button, True, t))


def release(director, button, t):
    """A clean release."""
    director.handle(ButtonEvent(button, False, t))


def tap(director, button, t):
    """A short press and release."""
    press(director, button, t)
    release(director, button, t + 0.05)


def grow(catalog, scene_id, frames):
    """Give a scene in the catalog a new frame count."""
    catalog.scene_list = [
        dataclasses.replace(s, frame_count=frames) if s.id == scene_id else s
        for s in catalog.scene_list
    ]


def open_service(director, t):
    """Hold both scene buttons until the service mode opens; returns when."""
    press(director, PREV, t)
    press(director, NEXT, t)
    release(director, PREV, t + HALTEN)
    release(director, NEXT, t + HALTEN)
    assert director.view(t + HALTEN).service is not None
    return t + HALTEN


# Section 5: scenes and preview


@pytest.mark.parametrize(
    ("buttons", "expected"),
    [
        pytest.param([NEXT], "b", id="next"),
        pytest.param([PREV], "c", id="prev-wraps-to-last"),
        pytest.param([NEXT, NEXT, NEXT], "a", id="next-wraps-to-first"),
    ],
)
def test_s1_scene_buttons_change_scene_at_once_in_a_ring(buttons, expected):
    director, _ = make(scene("a"), scene("b"), scene("c"))
    t = 10.0
    for button in buttons:
        tap(director, button, t)
        t += 0.1
    view = director.view(t)

    assert view.scene_id == expected
    assert view.preview.alpha == 1.0


def test_s2_every_scene_starts_at_frame_0_with_play():
    director, _ = make(scene("a"), scene("b"))
    tap(director, PLAY, 5.0)
    tap(director, NEXT, 6.0)

    view = director.view(6.0 + V + 1.0)

    assert (view.scene_id, view.frame, view.paused) == ("b", FPS, False)


def test_s3_scene_change_aborts_the_ride_and_ignores_the_held_key():
    gate = InputGate(P)
    director = Director(FakeCatalog([scene("a"), scene("b")]), P, gate)

    def feed(button, pressed, t):
        events = gate.feed(RawEvent(button, pressed, False, t))
        for event in events:
            director.handle(event)
        return events

    director.update(0.0)
    feed(FORWARD, True, 5.0)
    feed(NEXT, True, 6.0)
    feed(NEXT, False, 6.1)
    # Held through the preview, let go during playback.
    let_go = feed(FORWARD, False, 6.0 + V + 0.5)

    view = director.view(6.0 + V + 1.0)

    assert not let_go
    assert (view.scene_id, view.frame, view.speed) == ("b", FPS, FPS)


def test_s4_rapid_next_presses_restart_the_preview_time():
    director, _ = make(scene("a"), scene("b"), scene("c"), scene("d"))
    for t in (10.0, 11.0, 12.0):
        tap(director, NEXT, t)

    held = director.view(12.0 + V - 0.01)
    playing = director.view(12.0 + V + 1.0)

    assert (held.scene_id, held.frame, held.preview.alpha) == ("d", 0, 1.0)
    assert (playing.scene_id, playing.frame) == ("d", FPS)


def test_s5_scene_press_while_the_other_is_held_does_not_change_scene():
    director, _ = make(scene("a"), scene("b"), scene("c"))
    press(director, PREV, 10.0)
    press(director, NEXT, 10.5)
    release(director, NEXT, 10.6)
    release(director, PREV, 10.7)

    assert director.view(11.0).scene_id == "c"


@pytest.mark.parametrize(
    ("real", "duration"),
    [
        pytest.param(7 * DAY, "7 Tage in 45 Sekunden", id="with-timestamps"),
        pytest.param(None, None, id="without-timestamps"),
    ],
)
def test_s6_preview_card_shows_position_title_description_duration(
    real, duration
):
    director, _ = make(
        scene("a", 45 * FPS, title="Wiese", description="Gras", real=real),
        scene("b"),
    )
    view = director.view(1.0)

    assert view.preview == PreviewCard(
        alpha=1.0,
        position_text="ZEITMASCHINE — 01 / 02",
        title="Wiese",
        description="Gras",
        duration_text=duration,
    )
    assert (view.frame, view.dim) == (0, PREVIEW_DIM)


@pytest.mark.parametrize(
    ("t", "alpha", "frame"),
    [
        pytest.param(V - 0.01, 1.0, 0, id="held"),
        pytest.param(V + PREVIEW_FADE / 2, 0.5, int(PREVIEW_FADE / 2 * FPS)),
        pytest.param(V + PREVIEW_FADE, None, int(PREVIEW_FADE * FPS)),
    ],
)
def test_s7_preview_fades_into_running_playback(t, alpha, frame):
    director, _ = make(scene("a"))
    view = director.view(t)

    if alpha is None:
        assert (view.preview, view.dim) == (None, 0.0)
    else:
        assert view.preview.alpha == pytest.approx(alpha)
        assert view.dim == pytest.approx(PREVIEW_DIM * alpha)
    assert view.frame == frame


def test_s8_play_ends_the_preview_and_starts_playback():
    director, _ = make(scene("a"))
    tap(director, PLAY, 1.0)

    assert director.view(1.0).preview is None
    view = director.view(2.0)
    assert (view.frame, view.paused) == (FPS, False)


def test_s9_forward_ends_the_preview_and_rides_from_the_start():
    director, _ = make(scene("a"))
    press(director, FORWARD, 1.0)
    view = director.view(1.0)

    assert view.preview is None
    assert view.speed == P.spul_start * FPS
    assert view.overlay.symbol is Symbol.FORWARD


def test_s9_back_ends_the_preview_and_bumps_at_the_start():
    director, _ = make(scene("a"))
    press(director, BACK, 1.0)
    view = director.view(1.0)

    assert view.preview is None
    assert (view.frame, view.overlay.bump) == (0, 1.0)


def test_s10_empty_catalog_shows_the_title_and_takes_every_button():
    director, _ = make()
    for i, button in enumerate(Button):
        tap(director, button, 1.0 + i)
    view = director.view(10.0)

    assert view.empty
    assert (view.scene_id, view.preview, view.overlay) == (None, None, None)


def test_s10_recovers_when_scenes_appear():
    director, catalog = make()
    director.update(5.0)
    catalog.scene_list = [scene("a")]

    assert director.view(5.0).preview.alpha == 1.0
    view = director.view(5.0 + V + 1.0)
    assert (view.scene_id, view.frame, view.empty) == ("a", FPS, False)


def test_s10_scenes_without_frames_are_skipped_and_not_counted():
    director, _ = make(scene("a", 0), scene("b"), scene("c"))
    view = director.view(1.0)

    assert view.scene_id == "b"
    assert view.preview.position_text == "ZEITMASCHINE — 01 / 02"


def test_s10_vanished_scene_goes_to_the_scene_now_at_its_place():
    director, catalog = make(scene("a"), scene("b"), scene("c"))
    tap(director, NEXT, 10.0)
    catalog.scene_list = [scene("a"), scene("c")]

    view = director.view(11.0)

    assert (view.scene_id, view.preview.alpha) == ("c", 1.0)


# Section 5a: live scene


def test_l1_l7_start_with_the_live_scene_unless_it_has_no_frame():
    live = scene("live", live=True, fresh=True)

    started, _ = make(live, scene("b"))
    empty_live, _ = make(dataclasses.replace(live, frame_count=0), scene("b"))

    assert started.view(0.0).scene_id == "live"
    assert empty_live.view(0.0).scene_id == "b"


def test_l2_new_frames_keep_the_position_and_shrink_the_progress():
    director, catalog = make(scene("live", 301, live=True, fresh=True))
    tap(director, PLAY, 1.0)
    tap(director, PLAY, 3.0)  # paused at frame 60
    grow(catalog, "live", 601)

    view = director.view(3.5)

    assert view.frame == 2 * FPS
    assert view.overlay.progress == pytest.approx(60 / 600)


def test_l3_forward_to_the_stop_reaches_jetzt():
    director, _ = make(scene("live", 300, live=True, fresh=True))
    press(director, FORWARD, 1.0)

    view = director.view(9.0)

    assert (view.frame, view.overlay.time_label) == (299, "JETZT")


def test_l4_visitor_mode_stays_at_the_newest_frame_of_a_fresh_live_scene():
    director, catalog = make(scene("live", 30, live=True, fresh=True))
    tap(director, PLAY, 1.0)
    end = 1.0 + 29 / FPS

    stays = director.view(end + ENDE + 0.5)
    grow(catalog, "live", 31)
    director.update(end + ENDE + 0.5)
    moved_on = director.view(end + ENDE + 0.5 + 1.5 / FPS)

    assert (stays.scene_id, stays.frame, stays.preview) == ("live", 29, None)
    assert moved_on.frame == 30


def test_l4_attract_mode_leaves_a_fresh_live_scene_after_ende_halten():
    director, _ = make(scene("live", 30, live=True, fresh=True), scene("b"))
    end = V + 29 / FPS

    assert director.view(end + ENDE - 0.01).scene_id == "live"
    assert director.view(end + ENDE + 0.01).scene_id == "b"


@pytest.mark.parametrize(
    ("fresh", "duration"),
    [
        pytest.param(True, "seit 3 Tagen · live", id="fresh"),
        pytest.param(False, "3 Tage in 10 Sekunden", id="l6-stale"),
    ],
)
def test_l5_preview_of_a_fresh_live_scene_says_since_when(fresh, duration):
    director, _ = make(
        scene("live", 10 * FPS, live=True, fresh=fresh, real=3 * DAY)
    )

    assert director.view(0.0).preview.duration_text == duration


def test_l6_stale_live_scene_restarts_at_its_end_in_visitor_mode():
    director, _ = make(scene("live", 30, live=True, fresh=False))
    tap(director, PLAY, 1.0)
    end = 1.0 + 29 / FPS

    view = director.view(end + ENDE + 0.01)

    assert (view.scene_id, view.frame, view.preview) == ("live", 0, None)


# Z14, Z15: end of a scene


@pytest.mark.parametrize(
    ("visitor", "scene_id", "has_preview"),
    [
        pytest.param(True, "a", False, id="visitor-same-scene-from-start"),
        pytest.param(False, "b", True, id="attract-next-preview"),
    ],
)
def test_z14_after_ende_halten_at_the_end(visitor, scene_id, has_preview):
    director, _ = make(scene("a", 30), scene("b", 30))
    start = V
    if visitor:
        start = 1.0
        tap(director, PLAY, start)
    end = start + 29 / FPS

    held = director.view(end + ENDE - 0.01)
    after = director.view(end + ENDE + 0.01)

    assert (held.scene_id, held.frame) == ("a", 29)
    assert after.scene_id == scene_id
    assert (after.preview is not None, after.frame) == (has_preview, 0)


def test_z14_ride_ending_at_the_end_with_play_holds_then_restarts():
    director, _ = make(scene("a", 300))
    press(director, FORWARD, 1.0)
    release(director, FORWARD, 10.0)

    held = director.view(10.0 + ENDE - 0.01)
    restarted = director.view(10.0 + ENDE + 0.01)

    assert (held.frame, restarted.frame, restarted.preview) == (299, 0, None)


def test_z15_paused_at_the_end_nothing_happens():
    director, _ = make(scene("a", 30), scene("b", 30))
    tap(director, PLAY, 1.0)
    tap(director, PLAY, 3.0)  # paused on the last frame

    view = director.view(3.0 + TIMEOUT - 0.01)

    assert (view.scene_id, view.frame, view.paused) == ("a", 29, True)


# Section 6: automatic sequence


def test_a1_without_input_the_first_scene_starts_with_its_preview():
    director, _ = make(scene("a"), scene("b"))
    view = director.view(0.0)

    assert director.attract
    assert (view.scene_id, view.preview.alpha) == ("a", 1.0)


def test_a2_attract_mode_plays_all_scenes_in_a_loop():
    director, _ = make(scene("a", 30), scene("b", 30), scene("c", 30))
    cycle = V + 29 / FPS + ENDE

    seen = [director.view(k * cycle + 0.1).scene_id for k in range(4)]

    assert seen == ["a", "b", "c", "a"]


def test_a2_z14_attract_mode_leaves_a_live_scene_growing_faster_than_ende():
    director, catalog = make(
        scene("live", 30, live=True, fresh=True), scene("b")
    )
    end = V + 29 / FPS
    director.update(end)
    for k in range(1, 4):  # a new frame every ENDE / 4
        grow(catalog, "live", 30 + k)
        director.update(end + k * ENDE / 4)

    assert director.view(end + ENDE - 0.01).scene_id == "live"
    assert director.view(end + ENDE + 0.01).scene_id == "b"


@pytest.mark.parametrize(
    ("t", "attract"),
    [(1.0 + TIMEOUT - 0.01, False), (1.0 + TIMEOUT, True)],
)
def test_a3_attract_mode_after_inaktiv_timeout_without_a_press(t, attract):
    director, _ = make(scene("a"))
    tap(director, PLAY, 1.0)
    director.update(t)

    assert director.attract is attract


def test_a3_attract_mode_lifts_a_pause_and_continues_the_scene():
    director, _ = make(scene("a"), scene("b"))
    tap(director, PLAY, 1.0)
    tap(director, PLAY, 2.0)  # paused at frame 30

    view = director.view(2.0 + TIMEOUT + 1.0)

    assert (view.scene_id, view.frame, view.paused) == ("a", 2 * FPS, False)


def test_a3_paused_at_the_end_moves_on_after_inaktiv_timeout():
    director, _ = make(scene("a", 30), scene("b", 30))
    tap(director, PLAY, 1.0)
    tap(director, PLAY, 3.0)  # paused on the last frame

    view = director.view(3.0 + TIMEOUT + ENDE + 0.01)

    assert (view.scene_id, view.preview.alpha) == ("b", 1.0)


@pytest.mark.parametrize("button", list(Button))
def test_a4_every_press_starts_visitor_mode(button):
    director, _ = make(scene("a"), scene("b"))
    press(director, button, 1.0)

    assert not director.attract


def test_a4_a_release_does_not_extend_visitor_mode():
    director, _ = make(scene("a"))
    press(director, PLAY, 1.0)
    release(director, PLAY, 30.0)
    director.update(1.0 + TIMEOUT)

    assert director.attract


# Section 7: E1, E6


@pytest.mark.parametrize(
    ("button", "t", "paused", "symbol"),
    [
        pytest.param(FORWARD, V + 0.1, False, Symbol.FORWARD, id="forward"),
        pytest.param(PLAY, V + 0.1, False, Symbol.PLAY, id="s8-play-starts"),
        pytest.param(
            PLAY, V + PREVIEW_FADE, True, Symbol.PAUSE, id="play-after-fade"
        ),
    ],
)
def test_s8_e1_a_press_cuts_the_preview_fade_and_acts(
    button, t, paused, symbol
):
    director, _ = make(scene("a"))
    press(director, button, t)
    view = director.view(t)

    assert view.preview is None
    assert (view.paused, view.overlay.symbol) == (paused, symbol)


def test_e6_service_mode_opens_after_both_scene_buttons_held():
    director, _ = make(scene("a"), scene("b"))
    press(director, PREV, 10.0)
    press(director, NEXT, 10.5)

    assert director.view(10.5 + HALTEN - 0.01).service is None
    assert director.view(10.5 + HALTEN).service is not None


def test_e6_service_screen_shows_scene_count_and_status_lines():
    director, _ = make(scene("a", 0), scene("b"), scene("c"))
    director.set_status_lines(["Version 1.0", "Frei: 12 GB"])
    t = open_service(director, 10.0)

    view = director.view(t)

    assert view.service.lines == (
        "Szenen: 3 (2 mit Bildern)",
        "Version 1.0",
        "Frei: 12 GB",
    )
    assert (view.preview, view.overlay, view.paused) == (None, None, False)


@pytest.mark.parametrize("button", [BACK, PREV, NEXT])
def test_e6_any_button_but_play_and_forward_closes_service_and_nothing_else(
    button,
):
    director, _ = make(scene("a"), scene("b"))
    tap(director, PLAY, 1.0)
    t = open_service(director, 10.0)
    before = director.view(t)
    press(director, button, t + 1.0)

    view = director.view(t + 1.0)

    assert view.service is None
    assert view.scene_id == before.scene_id
    assert (view.speed, view.overlay) == (FPS, None)


@pytest.mark.parametrize("button", [PLAY, FORWARD])
def test_e6_play_or_forward_in_service_mode_does_not_act_or_close(button):
    director, _ = make(scene("a"), scene("b"))
    tap(director, PLAY, 1.0)
    t = open_service(director, 10.0)
    tap(director, button, t + 1.0)

    view = director.view(t + 2.0)

    assert view.service is not None
    assert view.speed == FPS
    assert not (view.shutdown_requested or view.desktop_requested)


@pytest.mark.parametrize(
    ("released_after", "t", "progress", "requested"),
    [
        pytest.param(None, HALTEN / 2, 0.5, False, id="holding"),
        pytest.param(None, HALTEN, 1.0, True, id="held"),
        pytest.param(HALTEN / 2, HALTEN, 0.0, False, id="let-go-early"),
    ],
)
def test_e6_play_held_service_halten_requests_shutdown(
    released_after, t, progress, requested
):
    director, _ = make(scene("a"))
    start = open_service(director, 10.0) + 1.0
    press(director, PLAY, start)
    if released_after is not None:
        release(director, PLAY, start + released_after)

    view = director.view(start + t)

    assert view.service.shutdown_progress == pytest.approx(progress)
    assert view.shutdown_requested is requested
    assert director.shutdown_requested is requested


@pytest.mark.parametrize(
    ("released_after", "t", "requested"),
    [
        pytest.param(None, HALTEN - 0.01, False, id="holding"),
        pytest.param(None, HALTEN, True, id="held"),
        pytest.param(HALTEN / 2, HALTEN, False, id="let-go-early"),
    ],
)
def test_e6_e7_forward_held_service_halten_requests_the_desktop(
    released_after, t, requested
):
    director, _ = make(scene("a"))
    start = open_service(director, 10.0) + 1.0
    press(director, FORWARD, start)
    if released_after is not None:
        release(director, FORWARD, start + released_after)

    view = director.view(start + t)

    assert view.desktop_requested is requested
    assert director.desktop_requested is requested
    assert not view.shutdown_requested


@pytest.mark.parametrize(
    ("idle", "is_open"),
    [(SERVICE_TIMEOUT - 0.01, True), (SERVICE_TIMEOUT, False)],
)
def test_e6_service_closes_after_30_s_without_a_press(idle, is_open):
    director, _ = make(scene("a"))
    t = open_service(director, 10.0)

    assert (director.view(t + idle).service is not None) is is_open


def test_e6_presses_in_service_mode_count_for_visitor_mode():
    director, _ = make(scene("a"))
    t = open_service(director, 10.0)
    tap(director, PLAY, t + 20.0)
    director.update(t + 20.0 + TIMEOUT - 0.01)

    assert not director.attract


# Section 8: display


def test_o1_plain_playback_shows_nothing_over_the_frame():
    director, _ = make(scene("a"))
    view = director.view(V + 10.0)

    assert (view.preview, view.overlay, view.paused) == (None, None, False)


@pytest.mark.parametrize(
    ("after", "alpha"),
    [
        (NACHLAUF, 1.0),
        (NACHLAUF + OVERLAY_FADE / 2, 0.5),
        (NACHLAUF + OVERLAY_FADE, None),
    ],
)
def test_o2_overlay_fades_overlay_nachlauf_after_the_last_activity(
    after, alpha
):
    director, _ = make(scene("a"))
    press(director, PLAY, 5.0)
    release(director, PLAY, 6.0)

    overlay = director.view(6.0 + after).overlay

    if alpha is None:
        assert overlay is None
    else:
        assert overlay.alpha == pytest.approx(alpha)


def test_o2_overlay_stays_while_a_ride_runs():
    director, _ = make(scene("a"))
    press(director, FORWARD, 5.0)

    assert director.view(5.0 + 3 * NACHLAUF).overlay.alpha == 1.0


def test_o2_overlay_fades_overlay_nachlauf_after_a_tapped_ride_ends():
    director, _ = make(scene("a"))
    tap(director, FORWARD, 5.0)
    ride_end = 5.0 + P.min_fahrt + P.ausrollen
    # Frame by frame, as the app calls it.
    for frame in range(1, 3 * FPS):
        director.update(5.0 + frame / (2 * FPS))

    lingers = director.view(ride_end + NACHLAUF - 0.05).overlay
    gone = director.view(ride_end + NACHLAUF + OVERLAY_FADE + 0.05).overlay

    assert (lingers.alpha, gone) == (1.0, None)


def test_o2_scene_press_shows_the_preview_without_overlay():
    director, _ = make(scene("a"), scene("b"))
    tap(director, PLAY, 5.0)
    tap(director, NEXT, 6.0)

    assert director.view(6.1).overlay is None


@pytest.mark.parametrize(
    ("presses", "symbol"),
    [
        pytest.param([(FORWARD, True)], Symbol.FORWARD, id="forward"),
        pytest.param([(BACK, True)], Symbol.BACK, id="back"),
        pytest.param([(PLAY, True)], Symbol.PAUSE, id="paused"),
        pytest.param(
            [(PLAY, True), (PLAY, False), (PLAY, True)],
            Symbol.PLAY,
            id="playing",
        ),
        pytest.param(
            [(BACK, True), (FORWARD, True), (FORWARD, False)],
            Symbol.BACK,
            id="z11-takeover",
        ),
    ],
)
def test_o3_overlay_symbol_shows_ride_or_base_state(presses, symbol):
    director, _ = make(scene("a"))
    t = 10.0
    for button, pressed in presses:
        director.handle(ButtonEvent(button, pressed, t))
        t += 0.1

    assert director.view(t).overlay.symbol is symbol


@pytest.mark.parametrize(
    ("frames", "progress"),
    [pytest.param(301, 0.5, id="middle"), pytest.param(1, 0.0, id="one")],
)
def test_o3_progress_runs_over_the_whole_scene(frames, progress):
    director, _ = make(scene("a", frames))
    tap(director, PLAY, 1.0)
    tap(director, PLAY, 1.0 + 150 / FPS)

    assert director.view(7.0).overlay.progress == pytest.approx(progress)


@pytest.mark.parametrize(
    ("after", "bump"),
    [(0.0, 1.0), (BUMP_FLASH / 2, 0.5), (BUMP_FLASH, 0.0)],
)
def test_o3_progress_bar_flashes_when_a_ride_hits_a_bound(after, bump):
    director, _ = make(scene("a"))
    press(director, BACK, 1.0)

    assert director.view(1.0 + after).overlay.bump == pytest.approx(bump)


def test_o4_pause_symbol_stays_while_paused():
    director, _ = make(scene("a"))
    tap(director, PLAY, 5.0)
    view = director.view(5.0 + TIMEOUT - 1.0)

    assert (view.paused, view.overlay) == (True, None)


def test_o4_pause_symbol_follows_play_at_once_during_a_ride():
    director, _ = make(scene("a"))
    press(director, FORWARD, 5.0)
    tap(director, PLAY, 5.5)
    view = director.view(5.6)

    assert (view.paused, view.overlay.symbol) == (True, Symbol.FORWARD)


@pytest.mark.parametrize(
    ("frame_time", "label"),
    [
        pytest.param(
            FrameTime(2 * DAY + 50_000, datetime(2026, 7, 3, 14, 32), True),
            "Tag 03 · 14:32",
            id="wall-confirmed",
        ),
        pytest.param(
            FrameTime(2 * DAY + 50_000, datetime(2026, 7, 3, 14, 32), False),
            "Tag 03 · 13 h",
            id="l9-wall-unconfirmed",
        ),
        pytest.param(None, None, id="no-time"),
    ],
)
def test_o6_overlay_shows_the_real_time_of_the_frame(frame_time, label):
    director, _ = make(scene("a"), times={("a", FPS): frame_time})
    tap(director, PLAY, 1.0)
    tap(director, PLAY, 2.0)  # paused at frame 30

    assert director.view(2.5).overlay.time_label == label


@pytest.mark.parametrize(
    ("fresh", "pause_t", "label"),
    [
        pytest.param(True, 3.0, "JETZT", id="newest-frame"),
        pytest.param(True, 1.5, "Tag 01 · 00 h", id="before-newest"),
        pytest.param(False, 3.0, "Tag 01 · 00 h", id="l6-stale"),
    ],
)
def test_o7_live_scene_shows_jetzt_at_the_newest_frame(fresh, pause_t, label):
    times = {("live", i): FrameTime(i * 60.0, None, False) for i in range(30)}
    director, _ = make(scene("live", 30, live=True, fresh=fresh), times=times)
    tap(director, PLAY, 1.0)
    tap(director, PLAY, pause_t)

    assert director.view(pause_t + 0.1).overlay.time_label == label


def test_o7_jetzt_stays_while_playback_catches_up_with_a_new_frame():
    times = {("live", i): FrameTime(i * 60.0, None, False) for i in range(31)}
    director, catalog = make(
        scene("live", 30, live=True, fresh=True), times=times
    )
    tap(director, PLAY, 1.0)
    end = 1.0 + 29 / FPS
    director.update(end + 0.1)
    grow(catalog, "live", 31)

    view = director.view(end + 0.1)

    assert (view.frame, view.overlay.time_label) == (29, "JETZT")


# Texts


def test_s6_position_text_counts_with_two_digits():
    assert position_text(3, 12) == "ZEITMASCHINE — 03 / 12"


@pytest.mark.parametrize(
    ("real", "runtime", "text"),
    [
        (7 * DAY, 45.0, "7 Tage in 45 Sekunden"),
        (2 * DAY, 1.0, "2 Tage in 1 Sekunde"),
        (2 * DAY - 1, 119.4, "48 Stunden in 119 Sekunden"),
        (2 * 3600, 120.0, "2 Stunden in 2 Minuten"),
        (2 * 3600 - 1, 0.2, "120 Minuten in 1 Sekunde"),
        (5 * 3600 + 1700, 30.0, "5 Stunden in 30 Sekunden"),
    ],
)
def test_s6_duration_text_picks_the_unit_and_number(real, runtime, text):
    assert duration_text(real, runtime) == text


@pytest.mark.parametrize(
    ("real", "text"),
    [
        (3 * DAY, "seit 3 Tagen · live"),
        (5 * 3600, "seit 5 Stunden · live"),
        (10 * 60, "seit 10 Minuten · live"),
        (30.0, "seit 30 Sekunden · live"),
        (1.0, "seit 1 Sekunde · live"),
    ],
)
def test_l5_live_text_uses_the_dative(real, text):
    assert live_text(real) == text


@pytest.mark.parametrize(
    ("elapsed", "wall", "text"),
    [
        (0.0, None, "Tag 01 · 00 h"),
        (2 * DAY + 14 * 3600 + 3599, None, "Tag 03 · 14 h"),
        (2 * DAY + 1, datetime(2026, 7, 3, 14, 32, 59), "Tag 03 · 14:32"),
        (99 * DAY, None, "Tag 100 · 00 h"),
    ],
)
def test_o6_time_label_shows_day_and_clock_or_hours(elapsed, wall, text):
    assert time_label(elapsed, wall) == text
