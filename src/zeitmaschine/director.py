"""Scene sequence and modes as pure logic: buttons and time in, a View out.

Covers preview, playback, visitor and attract mode, the live scene and the
service mode (spec S1-S10, L1-L7, A1-A4, E1, E6, E7, O1-O7, Z14, Z15).
"""

import logging
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from zeitmaschine.events import Button, ButtonEvent
from zeitmaschine.input_gate import InputGate
from zeitmaschine.params import Params
from zeitmaschine.transport import Direction, Transport
from zeitmaschine.view import (
    NOW_LABEL,
    Overlay,
    PreviewCard,
    ServiceView,
    Symbol,
    View,
    duration_text,
    live_text,
    position_text,
    scene_count_line,
    time_label,
)

logger = logging.getLogger(__name__)

# Fade of the preview card into playback (S7).
PREVIEW_FADE = 0.5
# How dark the first frame is under a fully shown preview card (S6).
PREVIEW_DIM = 0.6
# Fade of the overlay after OVERLAY_NACHLAUF (O2).
OVERLAY_FADE = 0.3
# Flash of the progress bar when a ride hits a bound (Z12).
BUMP_FLASH = 0.3
# The service mode closes after this long without a press (E6).
SERVICE_TIMEOUT = 30.0

# The transport is stepped this far past the predicted end of a scene, so
# rounding cannot leave it a hair short of the last frame.
_END_NUDGE = 1e-6

_DIRECTIONS = {
    Button.BACK: Direction.BACKWARD,
    Button.FORWARD: Direction.FORWARD,
}
_SCENE_STEPS = {Button.PREV: -1, Button.NEXT: 1}


@dataclass(frozen=True)
class SceneInfo:  # pylint: disable=too-many-instance-attributes
    """A scene as the catalog knows it.

    live_fresh: the newest frame is younger than LIVE_FRISCH (L6).
    real_duration_s: recorded time from first to last frame, None without
    timestamps.
    hidden: hidden in the web interface; the player never gets such a
    scene (S11), only a catalog that includes hidden ones lists it.
    """

    id: str
    title: str
    description: str | None
    frame_count: int
    is_live: bool
    live_fresh: bool
    real_duration_s: float | None
    hidden: bool = False


@dataclass(frozen=True)
class FrameTime:
    """When a frame was recorded (O6, L9).

    elapsed_s counts from the recording start; wall is local time and only
    shown when wall_confirmed.
    """

    elapsed_s: float
    wall: datetime | None
    wall_confirmed: bool


class Catalog(Protocol):
    """The scenes as step 2.1 provides them.

    The director calls both methods from the render loop, every frame, so
    they return data held in memory and do no file I/O. Refreshing it from
    disk is the app's job.
    """

    def scenes(self) -> Sequence[SceneInfo]:
        """The current scenes in display order, live scene first (L1).

        From memory, without file I/O.
        """

    def frame_time(self, scene_id: str, index: int) -> FrameTime | None:
        """Time info of one frame, None if there is none.

        From memory, without file I/O.
        """


def _fade_out(elapsed: float, duration: float) -> float:
    """1 until elapsed reaches 0, then linearly down to 0 over duration."""
    return min(1.0, max(0.0, 1.0 - elapsed / duration))


class Director:  # pylint: disable=too-many-instance-attributes
    """Scene sequence, modes and what the display shows.

    Every call takes the current time and first advances to it. A time
    earlier than the last one, or not finite, counts as no time passing.
    """

    def __init__(
        self, catalog: Catalog, params: Params, gate: InputGate
    ) -> None:
        self._catalog = catalog
        self._params = params
        self._gate = gate
        self._t: float | None = None
        self._scene_total = 0
        self._playable: list[SceneInfo] = []
        self._index = 0
        self._scene: SceneInfo | None = None
        # None while the preview card is held; then playback runs.
        self._transport: Transport | None = None
        self._preview_until: float | None = None
        self._fade_from: float | None = None
        # Start of the hold at the end of the scene (Z14).
        self._end_since: float | None = None
        # O7: the newest frame of a fresh live scene was reached at 1x and
        # playback has not left 1x since, so it is catching up with JETZT.
        self._at_now = False
        # No press yet: attract mode from the start (A1).
        self._last_press_t: float | None = None
        self._attract = True
        # Buttons down as the director has seen them, with press times.
        self._down: dict[Button, float] = {}
        # Directions handed to the transport and not released, in press
        # order; the last one drives the ride, as in the transport.
        self._held_dirs: list[Direction] = []
        self._ride_dir = Direction.FORWARD
        # Last press or release, or end of a ride; None: no overlay.
        self._last_activity: float | None = None
        self._service_hold_from: float | None = None
        # Set while the service mode is open.
        self._service_last_press: float | None = None
        self._shutdown_hold_from: float | None = None
        self._shutdown_requested = False
        self._desktop_hold_from: float | None = None
        self._desktop_requested = False
        self._status_lines: tuple[str, ...] = ()

    @property
    def attract(self) -> bool:
        """Attract mode (True) or visitor mode (False)."""
        return self._attract

    @property
    def shutdown_requested(self) -> bool:
        """Play was held in the service mode; the app shuts down."""
        return self._shutdown_requested

    @property
    def desktop_requested(self) -> bool:
        """Forward was held in the service mode; the app makes way (E7)."""
        return self._desktop_requested

    def set_status_lines(self, lines: Sequence[str]) -> None:
        """System status for the service screen, as the app reads it."""
        self._status_lines = tuple(lines)

    def update(self, t: float) -> None:
        """Advance to time t."""
        self._advance(t)

    def handle(self, event: ButtonEvent) -> None:
        """A clean button event from the input gate."""
        t = self._advance(event.t)
        if t is None:
            return
        if event.pressed:
            self._press(event.button, t)
        else:
            self._release(event.button, t)
        self._check_end(t)

    def view(self, t: float) -> View:
        """What the display shows at time t."""
        now = self._advance(t)
        service = None
        if self._service_last_press is not None:
            service = self._service_view(now)
        scene, transport = self._scene, self._transport
        if now is None or scene is None:
            return View(
                empty=True,
                service=service,
                shutdown_requested=self._shutdown_requested,
                desktop_requested=self._desktop_requested,
            )
        card_alpha = self._card_alpha(now)
        visible = service is None
        preview = None
        if visible and card_alpha > 0.0:
            preview = self._preview_card(card_alpha)
        overlay = None
        if visible and preview is None:
            overlay = self._overlay(now)
        paused = transport is not None and not transport.playing  # O4
        return View(
            scene_id=scene.id,
            frame=0 if transport is None else transport.frame,
            speed=0.0 if transport is None else transport.speed,
            dim=PREVIEW_DIM * card_alpha if preview is not None else 0.0,
            preview=preview,
            overlay=overlay,
            paused=visible and paused,
            service=service,
            shutdown_requested=self._shutdown_requested,
            desktop_requested=self._desktop_requested,
        )

    # Time

    def _advance(self, t: float) -> float | None:
        """Move to time t, firing every timer due on the way.

        Returns the time an event at t applies at, None before the first
        finite time.
        """
        if not math.isfinite(t):
            return self._t
        if self._t is None:
            self._t = t
            self._sync(t)
        while True:
            due, action = min(
                self._timers(), key=lambda timer: timer[0], default=(t, None)
            )
            if action is None or due > t:
                break
            self._run(max(due, self._t))
            action(self._t)
            self._check_end(self._t)
        self._run(max(t, self._t))
        self._sync(self._t)
        self._check_end(self._t)
        return self._t

    def _timers(self) -> list[tuple[float, Callable[[float], None]]]:
        params = self._params
        timers = []
        if self._preview_until is not None:
            timers.append((self._preview_until, self._end_preview))
        if not self._attract:
            timeout_t = self._last_press_t + params.inaktiv_timeout
            timers.append((timeout_t, self._enter_attract))
        transport = self._transport
        if (
            transport is not None
            and transport.playing
            and not transport.riding
            and not transport.at_end
        ):
            frames_left = self._scene.frame_count - 1 - transport.position
            end_t = self._t + frames_left / params.grund_fps
            timers.append((end_t, self._reach_end))
        if self._end_since is not None:
            timers.append(
                (self._end_since + params.ende_halten, self._end_scene)
            )
        if self._service_hold_from is not None:
            open_t = self._service_hold_from + params.service_halten
            timers.append((open_t, self._open_service))
        if self._service_last_press is not None:
            close_t = self._service_last_press + SERVICE_TIMEOUT
            timers.append((close_t, self._close_service))
        if self._shutdown_hold_from is not None:
            shutdown_t = self._shutdown_hold_from + params.service_halten
            timers.append((shutdown_t, self._request_shutdown))
        if self._desktop_hold_from is not None:
            desktop_t = self._desktop_hold_from + params.service_halten
            timers.append((desktop_t, self._request_desktop))
        return timers

    def _run(self, t: float) -> None:
        transport = self._transport
        if transport is not None:
            was_riding = transport.riding
            transport.update(t)
            if was_riding and not transport.riding:
                self._last_activity = t  # O2: the end of a ride is activity
        self._t = t
        self._track_now()

    def _track_now(self) -> None:
        """O7: once at the newest frame, JETZT stays while 1x catches up.

        Runs before the catalog's new frame count is taken, so the end is
        seen even when new frames arrive within the same refresh.
        """
        transport, scene = self._transport, self._scene
        if (
            transport is None
            or not transport.playing
            or transport.riding
            or not (scene.is_live and scene.live_fresh)
        ):
            self._at_now = False
        elif transport.at_end:
            self._at_now = True

    def _check_end(self, now: float) -> None:
        """Start or drop the hold at the end of the scene (Z14, Z15, L4)."""
        transport = self._transport
        holding = (
            transport is not None
            and transport.at_end
            and transport.playing
            and not transport.riding
            and not self._stays_at_now()
        )
        if holding:
            if self._end_since is None:
                self._end_since = now
        elif not self._attract:
            # A2: in attract mode new frames of a live scene do not restart
            # the hold, or frames faster than ENDE_HALTEN would keep it there.
            self._end_since = None

    def _stays_at_now(self) -> bool:
        """L4: in visitor mode a fresh live scene waits for new frames."""
        scene = self._scene
        return scene.is_live and scene.live_fresh and not self._attract

    # Timer actions

    def _end_preview(self, now: float) -> None:
        self._start_playback(now)
        self._fade_from = now  # S7

    def _enter_attract(self, now: float) -> None:
        logger.info("attract mode")
        self._attract = True
        if self._transport is not None and not self._transport.playing:
            self._transport.toggle_play(now)  # A3: a pause is lifted

    def _reach_end(self, now: float) -> None:
        self._transport.update(now + _END_NUDGE)

    def _end_scene(self, now: float) -> None:
        """Z14: the hold at the end is over."""
        if self._attract:
            self._show_preview((self._index + 1) % len(self._playable), now)
        else:
            self._start_playback(now)

    def _open_service(self, now: float) -> None:
        logger.info("service mode opened")
        self._service_hold_from = None
        self._service_last_press = now

    def _close_service(self, _now: float) -> None:
        logger.info("service mode closed")
        self._service_last_press = None
        self._shutdown_hold_from = None
        self._desktop_hold_from = None

    def _request_shutdown(self, _now: float) -> None:
        logger.warning("shutdown requested from the service mode")
        self._shutdown_hold_from = None
        self._shutdown_requested = True

    def _request_desktop(self, _now: float) -> None:
        logger.warning("desktop requested from the service mode")
        self._desktop_hold_from = None
        self._desktop_requested = True

    # Scenes

    def _sync(self, now: float) -> None:
        """Follow the catalog: new, vanished and growing scenes."""
        scenes = self._catalog.scenes()
        self._scene_total = len(scenes)
        # S10, L7: scenes without frames are skipped.
        self._playable = [s for s in scenes if s.frame_count >= 1]
        if not self._playable:
            if self._scene is not None:
                logger.warning("no playable scene left")
            self._scene = None
            self._transport = None
            self._held_dirs.clear()
            self._preview_until = None
            self._end_since = None
            return
        ids = [s.id for s in self._playable]
        if self._scene is None:
            self._show_preview(0, now)  # A1, L1
        elif self._scene.id not in ids:
            logger.info("scene %s is gone", self._scene.id)
            index = self._index if self._index < len(ids) else 0
            self._show_preview(index, now)
        else:
            self._index = ids.index(self._scene.id)
            scene = self._playable[self._index]
            if self._transport is not None:
                self._transport.set_frame_count(scene.frame_count)  # L2
            self._scene = scene

    def _show_preview(self, index: int, now: float) -> None:
        """Change to a scene and hold its preview card (S1-S4)."""
        self._index = index
        self._scene = self._playable[index]
        logger.debug("preview of scene %s", self._scene.id)
        self._transport = None
        self._held_dirs.clear()
        self._preview_until = now + self._params.vorschau_dauer
        self._fade_from = None
        self._end_since = None
        self._last_activity = None
        # S3: a held direction key acts again only after it is let go.
        for event in self._gate.suppress_until_release(
            [Button.BACK, Button.FORWARD], now
        ):
            self._down.pop(event.button, None)

    def _start_playback(self, now: float) -> None:
        """A new visit of the scene: frame 0, Play, 1x (S2)."""
        self._transport = Transport(self._scene.frame_count, self._params)
        self._transport.update(now)
        self._held_dirs.clear()
        self._preview_until = None
        self._fade_from = None
        self._end_since = None

    # Buttons

    def _press(self, button: Button, t: float) -> None:
        self._last_press_t = t
        if self._attract:
            logger.info("visitor mode")
            self._attract = False  # A4
        self._down[button] = t
        if self._service_last_press is not None:
            self._service_press(button, t)
        elif button in _SCENE_STEPS:
            self._scene_press(button, t)
        elif self._scene is not None:
            self._time_press(button, t)

    def _service_press(self, button: Button, t: float) -> None:
        """E6: buttons leave playback alone; Play and Forward hold, any
        other closes.
        """
        if button is Button.PLAY:
            self._service_last_press = t
            self._shutdown_hold_from = t
        elif button is Button.FORWARD:
            self._service_last_press = t
            self._desktop_hold_from = t  # E7
        else:
            self._close_service(t)

    def _scene_press(self, button: Button, t: float) -> None:
        other = Button.NEXT if button is Button.PREV else Button.PREV
        if other in self._down:
            self._service_hold_from = t  # S5: no change; E6 hold starts
            return
        if self._playable:
            step = _SCENE_STEPS[button]
            self._show_preview((self._index + step) % len(self._playable), t)

    def _time_press(self, button: Button, t: float) -> None:
        self._last_activity = t  # O2
        card_shown = self._card_alpha(t) > 0.0
        self._fade_from = None  # E1: a press cuts the fade of the card
        if self._transport is None:
            self._start_playback(t)  # S8, S9: the preview ends at once
        if button is Button.PLAY:
            # S8: while the card shows, also fading, Play does not pause.
            if not card_shown:
                self._transport.toggle_play(t)
            return
        direction = _DIRECTIONS[button]
        if direction in self._held_dirs:
            self._held_dirs.remove(direction)
        self._held_dirs.append(direction)
        self._ride_dir = direction
        self._transport.press(direction, t)

    def _release(self, button: Button, t: float) -> None:
        self._down.pop(button, None)
        if button in _SCENE_STEPS:
            self._service_hold_from = None
        if button is Button.PLAY:
            self._shutdown_hold_from = None
        if button is Button.FORWARD:
            self._desktop_hold_from = None
        if self._overlay_alpha(t) > 0.0:
            self._last_activity = t  # O2
        direction = _DIRECTIONS.get(button)
        if direction in self._held_dirs:
            self._held_dirs.remove(direction)
            if self._held_dirs:
                self._ride_dir = self._held_dirs[-1]  # Z11
            self._transport.release(direction, t)

    # View parts

    def _card_alpha(self, now: float) -> float:
        """1 while the preview card is held, then its fade (S7)."""
        if self._transport is None:
            return 1.0
        if self._fade_from is None:
            return 0.0
        return _fade_out(now - self._fade_from, PREVIEW_FADE)

    def _preview_card(self, alpha: float) -> PreviewCard:
        scene = self._scene
        return PreviewCard(
            alpha=alpha,
            position_text=position_text(self._index + 1, len(self._playable)),
            title=scene.title,
            description=scene.description,
            duration_text=self._duration_text(scene),
        )

    def _duration_text(self, scene: SceneInfo) -> str | None:
        """S6, L5."""
        if scene.real_duration_s is None:
            return None
        if scene.is_live and scene.live_fresh:
            return live_text(scene.real_duration_s)
        runtime_s = scene.frame_count / self._params.grund_fps
        return duration_text(scene.real_duration_s, runtime_s)

    def _overlay_alpha(self, now: float) -> float:
        transport = self._transport
        if self._last_activity is None or transport is None:
            return 0.0
        if transport.riding:
            return 1.0
        idle = now - self._last_activity - self._params.overlay_nachlauf
        return _fade_out(idle, OVERLAY_FADE)

    def _overlay(self, now: float) -> Overlay | None:
        alpha = self._overlay_alpha(now)
        if alpha <= 0.0:
            return None
        transport = self._transport
        if transport.riding:
            symbol = (
                Symbol.FORWARD
                if self._ride_dir is Direction.FORWARD
                else Symbol.BACK
            )
        else:
            symbol = Symbol.PLAY if transport.playing else Symbol.PAUSE
        last = self._scene.frame_count - 1
        bump = 0.0
        if transport.last_bump_t is not None:
            bump = _fade_out(now - transport.last_bump_t, BUMP_FLASH)
        return Overlay(
            alpha=alpha,
            symbol=symbol,
            progress=transport.position / last if last > 0 else 0.0,
            time_label=self._time_label(transport.frame),
            bump=bump,
        )

    def _time_label(self, frame: int) -> str | None:
        """O6, O7, L9."""
        scene = self._scene
        if scene.is_live and scene.live_fresh:
            # Catching up at 1x with new frames does not flash clock times.
            if frame == scene.frame_count - 1 or self._at_now:
                return NOW_LABEL
        frame_time = self._catalog.frame_time(scene.id, frame)
        if frame_time is None:
            return None
        wall = frame_time.wall if frame_time.wall_confirmed else None
        return time_label(frame_time.elapsed_s, wall)

    def _service_view(self, now: float) -> ServiceView:
        progress = 0.0
        if self._shutdown_requested:
            progress = 1.0
        elif self._shutdown_hold_from is not None:
            held = now - self._shutdown_hold_from
            progress = min(1.0, held / self._params.service_halten)
        count = scene_count_line(self._scene_total, len(self._playable))
        return ServiceView(
            lines=(count, *self._status_lines), shutdown_progress=progress
        )
