"""The player: one pass of the loop per display refresh.

The render loop only reads memory: input, director, loader bookkeeping,
drawing. Everything that touches the disk or the network (catalog refresh,
heartbeat, status lines, the camera preview) runs in a background thread;
the service actions, which may block for seconds, in one of their own.
"""

import json
import logging
import math
import os
import queue
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from importlib import metadata
from pathlib import Path
from typing import Any, Protocol

import pygame

from zeitmaschine.config import Config, DisplaySettings
from zeitmaschine.director import (
    Director,
    FrameTime,
    SceneInfo,
    ServiceAction,
)
from zeitmaschine.events import Button, RawEvent
from zeitmaschine.frames import Frame, FrameLoader, jpeg_decoder
from zeitmaschine.input_gate import InputGate
from zeitmaschine.renderer import DisplayConfig, Renderer
from zeitmaschine.scenes import (
    DEFAULT_INTERVAL_S,
    STATUS_FILE,
    STATUS_REWRITE_S,
    Crop,
    Scene,
    capture_interval,
    live_scenes,
    new_scene,
)
from zeitmaschine.service import (
    UNKNOWN,
    Aim,
    AimPicture,
    NetworkState,
    WlanPage,
    live_title,
    network_line,
    scene_titles,
    wlan_page,
)
from zeitmaschine.view import View, ago_text

logger = logging.getLogger(__name__)

WINDOW_SIZE = (540, 960)
HEARTBEAT_FILE = "player-heartbeat.json"
HEARTBEAT_S = 5.0
CATALOG_REFRESH_S = 2.0
STATS_PERIOD_S = 60.0
# Used when the driver does not report the display's refresh rate.
DEFAULT_HZ = 60.0

# A refresh interval longer than this many display periods is judder.
JUDDER_PERIODS = 1.5
# Longest start-up after a jump: a decode on the Pi takes 25-50 ms, plus
# the frames queued before it.
STARTUP_MAX_S = 0.25

_UPKEEP_TICK_S = 1.0
_JOIN_TIMEOUT_S = 5.0


class InputSource(Protocol):
    """Key edges from a device; see inputs.py."""

    desktop_requested: bool
    quit_requested: bool

    def initially_down(self) -> Iterable[Button]:
        """Buttons already held at start (E4)."""

    def poll(self, now: float) -> list[RawEvent]:
        """The raw events since the last call."""

    def close(self) -> None:
        """Release the device; the player calls it once it closes."""


class SceneCatalog(Protocol):
    """The director's catalog plus what the app needs (scenes.Catalog).

    recorder_status and live_age_s are as the last refresh found them.
    """

    recorder_status: dict[str, Any] | None
    live_age_s: float | None

    def scenes(self) -> Sequence[SceneInfo]:
        """The current scenes, from memory."""

    def frame_time(self, scene_id: str, index: int) -> FrameTime | None:
        """Time info of one frame, from memory."""

    def scene(self, scene_id: str) -> Scene | None:
        """The loaded scene, for frame paths, crop and generation."""

    def refresh(self) -> None:
        """Reread the disk; called from the background thread only."""


@dataclass(frozen=True)
class Actions:
    """What the player asks of the system (E6, E7, E8).

    switch_to_desktop, shutdown and reboot run once the player has closed
    its window. toggle_hotspot and new_wlan_password run in the action
    thread and may block; they return whether they worked. network_state
    is read in the background thread every CATALOG_REFRESH_S while the
    service mode is open or opening, and never raises: what it cannot
    read is None or NetworkMode.UNKNOWN. The Pi's versions are in
    system.py; on the Mac and in tests they only log.
    """

    switch_to_desktop: Callable[[], None]
    shutdown: Callable[[], None]
    reboot: Callable[[], None]
    toggle_hotspot: Callable[[], bool]
    new_wlan_password: Callable[[], bool]
    network_state: Callable[[], NetworkState]


def log_only_actions() -> Actions:
    """Actions that only log, for the Mac; the network is unknown."""
    return Actions(
        switch_to_desktop=_log_only("desktop (E7)"),
        shutdown=_log_only("shutdown (E6)"),
        reboot=_log_only("reboot (E6)"),
        toggle_hotspot=_log_only("hotspot on/off (E8)"),
        new_wlan_password=_log_only("new WLAN password (E8)"),
        network_state=lambda: NetworkState(address=network_address()),
    )


def _log_only(what: str) -> Callable[[], bool]:
    def act() -> bool:
        logger.info("%s requested, only logged here", what)
        return True

    return act


@dataclass(frozen=True)
class Refresh:
    """One pass of the loop: its time, the view and the frame drawn.

    end is the index of the scene's last frame, None without a scene.
    """

    t: float
    view: View
    frame: Frame | None
    end: int | None = None


@dataclass
class LostFrames:  # pylint: disable=too-many-instance-attributes
    """Frames lost while playing at 1x (P1); fed every refresh.

    Only refreshes at 1x count: speed GRUND_FPS, no preview card, not
    paused, no service screen; seconds is the time they cover. That
    includes the ENDE_HALTEN hold at the end of each loop and the live
    edge, where the transport keeps speed GRUND_FPS and nothing can be
    lost. Lost are a refresh without the wanted frame (wrong: a fallback
    or none), indices passed over (skipped) and refresh intervals over
    JUDDER_PERIODS display periods (judder). After a jump (another scene,
    the frame going back as in the Z14 restart, 1x starting, or the first
    step past the end playback sat at, onto a frame new in the live scene)
    the loader holds the previous picture until the new frame is decoded,
    by design: refreshes until the first hit are start-up refreshes, not
    lost, for at most STARTUP_MAX_S; every refresh after that without a
    hit is wrong.
    """

    grund_fps: int
    period: float
    seconds: float = 0.0
    wrong: int = 0
    skipped: int = 0
    judder: int = 0
    startup: int = 0
    longest_startup: int = 0
    # Start-up refreshes since the jump; None once a hit ended them.
    _run: int | None = None
    _run_start: float = 0.0
    _last: Refresh | None = None
    # The scene's last frame when playback last sat on it, until a jump.
    _edge: int | None = None

    @property
    def lost(self) -> int:
        """All lost frames."""
        return self.wrong + self.skipped + self.judder

    def add(self, refresh: Refresh) -> None:
        """Count a refresh."""
        view, last = refresh.view, self._last
        at_1x = (
            view.preview is None
            and view.service is None
            and not view.paused
            and math.isclose(view.speed, self.grund_fps)
        )
        self._last = refresh if at_1x else None
        if not at_1x:
            return
        hit = refresh.frame is not None and refresh.frame.index == view.frame
        if (
            last is None
            or last.view.scene_id != view.scene_id
            or view.frame < last.view.frame
            # The loader hears of a new live frame only once it arrives.
            or (self._edge is not None and view.frame > self._edge)
        ):
            self._run, self._run_start = 0, refresh.t
            self._edge = None
        else:
            self.seconds += refresh.t - last.t
        if view.frame == refresh.end:
            self._edge = view.frame
        if self._run is not None:
            if hit:
                self._run = None
                return
            if refresh.t - self._run_start <= STARTUP_MAX_S:
                self._run += 1
                self.startup += 1
                self.longest_startup = max(self.longest_startup, self._run)
                return
            self._run = None
        if not hit:
            self.wrong += 1
        self.skipped += max(0, view.frame - last.view.frame - 1)
        if refresh.t - last.t > JUDDER_PERIODS * self.period:
            self.judder += 1


def display_config(settings: DisplaySettings, windowed: bool) -> DisplayConfig:
    """A 540x960 window, or the display as configured.

    Without a configured size the display's own size is used.
    """
    size, fullscreen = settings.size, settings.fullscreen
    if windowed:
        size, fullscreen = WINDOW_SIZE, False
    elif size is None:
        pygame.display.init()
        size = pygame.display.get_desktop_sizes()[0]
    return DisplayConfig(
        size=size,
        fullscreen=fullscreen,
        rotation=settings.rotation,
        frame_rotation=settings.frame_rotation,
    )


class Player:  # pylint: disable=too-many-instance-attributes
    """Window, loader, director and the background thread, until close().

    clock and sleep are injected for tests; step() runs one refresh.
    """

    def __init__(  # pylint: disable=too-many-arguments
        self,
        config: Config,
        catalog: SceneCatalog,
        display: DisplayConfig,
        source: InputSource,
        actions: Actions,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._data_dir = config.data_dir
        self._catalog = catalog
        self._source = source
        self._actions = actions
        self._clock = clock
        self._sleep = sleep
        self._renderer = Renderer(display)
        pygame.mouse.set_visible(False)  # O1, in every mode
        hz = pygame.display.get_desktop_refresh_rates()[0] or DEFAULT_HZ
        self._period = 1.0 / hz
        self._due = clock()
        # The decode size ignores the crop on purpose: its insets only cut
        # a stamp border, so the cut frame still about covers the screen.
        decode = jpeg_decoder(*frame_oriented_size(display))
        self._loader = FrameLoader(
            self._frame_path,
            decode,
            config.workers,
            config.cache_mb * 2**20,
            display_hz=hz,
        )
        self._gate = InputGate(config.params, source.initially_down())
        self._director = Director(catalog, config.params, self._gate)
        self._version = _version()
        # zm update checks that the player it started runs the new commit.
        self._commit = running_commit()
        self._started = time.time()
        # Counts the openings of the service mode; render loop writes. The
        # status lines and an action's outcome carry the session they
        # were made for, so one that comes in after the mode closed never
        # shows in a later session.
        self._session = 0
        # Swapped whole by the background thread, read by the render loop.
        self._status_lines: tuple[int, tuple[str, ...]] = (0, ())
        self._aim_picture: AimPicture | None = None
        self._wlan_page: WlanPage | None = None
        # Aim requests the background thread runs; _wake hurries it.
        self._jobs: queue.SimpleQueue[ServiceAction] = queue.SimpleQueue()
        self._wake = threading.Event()
        # Set to have the background thread read status and network now.
        self._refresh_now = threading.Event()
        # Whether the service mode is open or opening; render loop writes.
        self._service_open = False
        # The service actions with their session, one at a time in order;
        # None ends the thread.
        self._action_jobs: queue.SimpleQueue[
            tuple[ServiceAction, int] | None
        ] = queue.SimpleQueue()
        # Those queued or running: confirmed again meanwhile, an action is
        # not queued twice, so a hanging nmcli cannot pile up hotspot
        # toggles whose count decides the mode it ends in.
        self._actions_pending: set[ServiceAction] = set()
        # The session and outcome of the last one, swapped whole.
        self._last_action: tuple[int, str] | None = None
        # Background thread only.
        self._aim = Aim(config.data_dir, decode)
        self._network: NetworkState | None = None
        self._end: Callable[[], None] | None = None
        self.lost_frames = LostFrames(config.params.grund_fps, self._period)
        # Passes of step(); the heartbeat only beats while they go on.
        self._steps = 0
        self._timing = _Timing(self._loader, self.lost_frames, clock())
        self._stop = threading.Event()
        self._upkeep_thread = threading.Thread(
            target=self._upkeep, name="player-upkeep", daemon=True
        )
        self._upkeep_thread.start()
        # A daemon, never joined: an action may hang in nmcli, and closing
        # must not wait for it.
        threading.Thread(
            target=self._run_actions, name="player-actions", daemon=True
        ).start()
        logger.info("player %s started, %.0f Hz", self._version, hz)

    @property
    def done(self) -> bool:
        """A quit, desktop or shutdown request ended the loop."""
        return self._end is not None

    def run(self) -> None:
        """Play until a request ends it, close, then act on the request."""
        try:
            while self._end is None:
                self.step()
        finally:
            self.close()
        self._end()

    def step(self) -> Refresh:
        """One refresh: input, director, frame, draw, present."""
        t = self._clock()
        for raw in self._source.poll(t):
            for event in self._gate.feed(raw):
                self._director.handle(event)
        for event in self._gate.tick(t):
            self._director.handle(event)
        session, lines = self._status_lines
        self._director.set_status_lines(
            lines if session == self._session else ()
        )
        view = self._director.view(t)
        self._note_service(view)
        requests = self._director.take_actions()
        info = next(
            (s for s in self._catalog.scenes() if s.id == view.scene_id), None
        )
        frame, crop = self._frame(view, info)
        self._renderer.draw(
            view, frame, crop, aim=self._aim_picture, wlan=self._wlan_page
        )
        self._renderer.present()
        self._pace(t)
        self._timing.presented(self._clock())
        if self._end is None:
            self._end = self._ending(requests)
        end = None if info is None else info.frame_count - 1
        refresh = Refresh(t, view, frame, end)
        self.lost_frames.add(refresh)
        self._steps += 1
        return refresh

    def close(self) -> None:
        """Stop the background thread, loader and source, close the window.

        Closing again does nothing.
        """
        if self._stop.is_set():
            return
        self._stop.set()
        self._wake.set()
        self._action_jobs.put(None)
        self._upkeep_thread.join(_JOIN_TIMEOUT_S)
        # Before the desktop action, which needs the buttons free (E7).
        self._source.close()
        self._loader.close()
        self._renderer.close()

    def _note_service(self, view: View) -> None:
        """Track whether the service mode is open, for the background
        thread; each opening starts a new session."""
        service_open = (
            view.service is not None or view.service_opening is not None
        )
        if service_open == self._service_open:
            return
        self._service_open = service_open
        if service_open:
            self._session += 1
            self._refresh_now.set()
            self._wake.set()

    def _frame(
        self, view: View, info: SceneInfo | None
    ) -> tuple[Frame | None, Crop | None]:
        """Ask the loader for the view's frame and those after it."""
        scene_id = view.scene_id
        if info is None:
            return None, None
        direction = -1 if view.speed < 0 else 1
        self._loader.want(
            scene_id, view.frame, direction, abs(view.speed), info.frame_count
        )
        scene = self._catalog.scene(scene_id)
        crop = scene.meta.crop if scene is not None else None
        return self._loader.get(scene_id, view.frame), crop

    def _frame_path(self, scene_id: str, index: int) -> Path:
        """Runs in the loader's workers."""
        scene = self._catalog.scene(scene_id)
        if scene is None:
            raise LookupError(f"scene {scene_id} is gone")
        return scene.frame_path(index)

    def _pace(self, started: float) -> None:
        # Without vsync (the offscreen driver) present returns at once;
        # sleep to the next refresh on a fixed schedule instead of
        # spinning, so oversleeping is made up next time. With vsync a
        # pass takes a whole refresh and this never sleeps.
        now = self._clock()
        self._due = max(self._due + self._period, now)
        if now - started < self._period / 2:
            self._sleep(self._due - now)

    def _ending(
        self, requests: list[ServiceAction]
    ) -> Callable[[], None] | None:
        if self._source.quit_requested:
            return lambda: logger.info("window closed")
        if self._source.desktop_requested:
            return self._actions.switch_to_desktop  # E7: Esc
        for request in requests:
            if request is ServiceAction.DESKTOP:
                return self._actions.switch_to_desktop  # E7
            if request is ServiceAction.SHUTDOWN:
                return self._actions.shutdown  # E6
            if request is ServiceAction.REBOOT:
                return self._actions.reboot  # E6
            if request in (ServiceAction.AIM_START, ServiceAction.AIM_STOP):
                self._jobs.put(request)
                self._wake.set()
            else:
                # They may block for seconds: not in the background
                # thread, whose heartbeat and preview request would lapse.
                if request not in self._actions_pending:
                    self._actions_pending.add(request)
                    self._action_jobs.put((request, self._session))
        return None

    # Background thread

    def _upkeep(self) -> None:
        """Service actions, camera preview, catalog refresh, status lines
        and heartbeat, until close()."""
        generations: dict[str, tuple[Scene, int]] = {}
        next_refresh = next_heartbeat = 0.0
        beat_steps: int | None = None
        beats = 0
        while True:
            # Before the work: a wake during it brings the next pass at once.
            self._wake.clear()
            now = time.monotonic()
            # Nothing that goes wrong here may stop the thread: without it
            # the show would no longer see new frames or report its health.
            try:
                self._run_jobs()
                self._aim_picture = self._aim.update()
                if self._refresh_now.is_set():
                    self._refresh_now.clear()
                    next_refresh = now
                if now >= next_refresh:
                    next_refresh = now + CATALOG_REFRESH_S
                    self._refresh_catalog(generations)
                    # Only shown in the service mode, so only read there.
                    if self._service_open:
                        self._refresh_service()
                # A player that fails on its first frame, or a frozen
                # screen, must not look healthy: the first beat comes
                # after the first frame, each next one only if the render
                # loop went on since.
                if now >= next_heartbeat and self._steps:
                    next_heartbeat = now + HEARTBEAT_S
                    steps = self._steps
                    if steps == beat_steps:
                        logger.warning("render loop stalled, no heartbeat")
                    else:
                        write_heartbeat(
                            self._data_dir / HEARTBEAT_FILE,
                            self._version,
                            self._commit,
                            self._started,
                            beats + 1,
                        )
                        beats += 1
                        beat_steps = steps
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception("background upkeep failed")
            self._wake.wait(_UPKEEP_TICK_S)
            if self._stop.is_set():
                return

    def _run_jobs(self) -> None:
        """Start or stop the camera preview as asked."""
        while True:
            try:
                request = self._jobs.get_nowait()
            except queue.Empty:
                return
            if request is ServiceAction.AIM_START:
                self._aim.start()
            else:
                self._aim.stop()

    def _refresh_service(self) -> None:
        session = self._session
        network = self._actions.network_state()
        if network != self._network:
            self._network = network
            self._wlan_page = wlan_page(network)
        self._status_lines = (session, self._read_status(network, session))

    # Action thread

    def _run_actions(self) -> None:
        """Run the service actions handed over, in order, until None."""
        while (job := self._action_jobs.get()) is not None:
            request, session = job
            self._last_action = (session, self._service_action(request))
            self._actions_pending.discard(request)
            self._refresh_now.set()  # show the outcome now
            self._wake.set()

    def _service_action(self, request: ServiceAction) -> str:
        """Run an action that may block; says in German how it went.

        A failure is logged and shown; playback goes on either way.
        """
        what = _ACTION_NAMES[request]
        if request is ServiceAction.NEW_LIVE_SCENE:
            try:
                return f"Neue Live-Szene „{self._new_live_scene()}“ gestartet"
            except Exception:  # pylint: disable=broad-exception-caught
                logger.exception("service action %s failed", request.name)
                return f"{what} fehlgeschlagen"
        try:
            if request is ServiceAction.HOTSPOT_TOGGLE:
                worked = self._actions.toggle_hotspot()
            else:
                worked = self._actions.new_wlan_password()
        except Exception as error:  # pylint: disable=broad-exception-caught
            # Only the type: the text of a failed nmcli call may hold the
            # WLAN password, and neither log nor screen may show it.
            logger.error(
                "service action %s failed: %s",
                request.name,
                type(error).__name__,
            )
            worked = False
        return f"{what} erledigt" if worked else f"{what} fehlgeschlagen"

    def _new_live_scene(self) -> str:
        """Start a new live scene as `scene new` does (E6); its title.

        It captures at the interval of the live scene it replaces, else at
        the default.
        """
        confirmed = clock_confirmed(
            self._catalog.recorder_status, self._status_age_s()
        )
        title = live_title(
            confirmed, date.today(), scene_titles(self._data_dir)
        )
        live = live_scenes(self._data_dir)
        interval_s = (
            capture_interval(live[0][1].interval_s)
            if live
            else DEFAULT_INTERVAL_S
        )
        scene_id = new_scene(self._data_dir, title, interval_s)
        logger.info(
            "new live scene %s (%s) from the service mode", scene_id, title
        )
        return title

    def _refresh_catalog(
        self, generations: dict[str, tuple[Scene, int]]
    ) -> None:
        self._catalog.refresh()
        for info in self._catalog.scenes():
            scene = self._catalog.scene(info.id)
            if scene is None:
                continue
            current = (scene, scene.generation)
            # A reread frame list may hold other frames at the same index.
            if generations.get(info.id, current) != current:
                self._loader.forget(info.id)
            generations[info.id] = current

    def _read_status(
        self, network: NetworkState, session: int
    ) -> tuple[str, ...]:
        """System status for the service screen (E6), in German; with
        the outcome of an action of this service session."""
        try:
            free_text = _gigabytes(shutil.disk_usage(self._data_dir).free)
        except OSError:
            free_text = UNKNOWN
        status = self._catalog.recorder_status
        status_age_s = self._status_age_s()
        lines = (
            f"Version {self._version}",
            f"Frei: {free_text}",
            f"Verlorene Frames: {self.lost_frames.lost}",
            clock_line(datetime.now(), clock_confirmed(status, status_age_s)),
            network_line(network),
            *recorder_lines(status, status_age_s, self._catalog.live_age_s),
        )
        if self._last_action is not None and self._last_action[0] == session:
            lines += (f"Letzte Aktion: {self._last_action[1]}",)
        return lines

    def _status_age_s(self) -> float | None:
        try:
            # mtime and time.time() are one clock, which need not be confirmed.
            return time.time() - (self._data_dir / STATUS_FILE).stat().st_mtime
        except OSError:
            return None


_ACTION_NAMES = {
    ServiceAction.HOTSPOT_TOGGLE: "Hotspot an/aus",
    ServiceAction.NEW_PASSWORD: "WLAN-Passwort neu",
    ServiceAction.NEW_LIVE_SCENE: "Neue Live-Szene",
}


# A few missed rewrites, so a slow tick is not taken for a dead recorder.
_STATUS_STALE_S = 3 * STATUS_REWRITE_S

_RECORDER_STATES = {
    "recording": "nimmt auf",
    "paused": "pausiert",
    "no_live_scene": "keine Live-Szene",
    "disk_low": "pausiert, Speicher knapp",
    "disk_error": "pausiert, freier Speicher unbekannt",
    "camera_error": "Kamerafehler",
    "write_error": "Schreibfehler",
    "error": "Fehler",
    "stopped": "beendet",
}


def recorder_lines(
    status: dict[str, Any] | None,
    status_age_s: float | None,
    age_s: float | None,
) -> tuple[str, ...]:
    """The recorder's status for the service screen (E6), in German.

    status is recorder-status.json, None if it is missing or unreadable,
    status_age_s the age of that file; age_s is how long ago the live
    scene's newest frame arrived.
    """
    if status is None:
        return ("Recorder-Status fehlt",)
    state, scene = status.get("state"), status.get("live_scene")
    free, error = status.get("free_disk_mb"), status.get("last_error")
    # A state of a newer recorder is shown as it is.
    state_text = (
        _RECORDER_STATES.get(state, state) if isinstance(state, str) else None
    )
    free_text = UNKNOWN
    if isinstance(free, int) and not isinstance(free, bool):
        free_text = _gigabytes(free * 2**20)
    state_text = state_text or UNKNOWN
    # A recorder that hangs or died leaves its last state in the file;
    # only a clean exit says so itself.
    if (
        state != "stopped"
        and status_age_s is not None
        and status_age_s > _STATUS_STALE_S
    ):
        state_text = f"meldet sich nicht (zuletzt: {state_text})"
    lines = [
        f"Recorder: {state_text}",
        f"Live-Szene: {scene if isinstance(scene, str) else UNKNOWN}",
        f"Letzte Aufnahme: {UNKNOWN if age_s is None else ago_text(age_s)}",
        f"Frei laut Recorder: {free_text}",
    ]
    if isinstance(error, str) and error:
        lines.append(f"Letzter Fehler: {error}")
    return tuple(lines)


def clock_confirmed(
    status: dict[str, Any] | None, status_age_s: float | None
) -> bool:
    """Whether the system clock is confirmed by network time now (L9).

    The player has no check of its own: the recorder asks timedatectl,
    with or without captures, and writes the answer as clock_confirmed.
    Only a fresh status counts, so after a reboot without a running
    recorder the old file does not vouch for a clock that may be wrong.
    """
    return (
        status is not None
        and status.get("clock_confirmed") is True
        and status_age_s is not None
        and status_age_s <= _STATUS_STALE_S
    )


def clock_line(now: datetime, confirmed: bool) -> str:
    """The time entry of the status line (E6)."""
    state = "bestätigt" if confirmed else "unbestätigt"
    return f"Uhrzeit: {now:%d.%m.%Y %H:%M}, {state}"


def _gigabytes(size: int) -> str:
    return f"{size / 1e9:.1f} GB".replace(".", ",")


def write_heartbeat(
    path: Path, version: str, commit: str, started: float, beats: int
) -> None:
    """Write the heartbeat atomically.

    `zm update` checks that commit is the new one, started (epoch
    seconds) after its restart, and beats counts on.
    """
    data = {
        "pid": os.getpid(),
        "monotonic": time.monotonic(),
        "wall": datetime.now().astimezone().isoformat(timespec="seconds"),
        "version": version,
        "commit": commit,
        "started": started,
        "beats": beats,
    }
    tmp = path.with_name(f".{path.name}.tmp")
    # No fsync: after a power cut a stale or missing heartbeat is right.
    tmp.write_text(json.dumps(data) + "\n", encoding="utf-8")
    tmp.replace(path)


def network_address() -> str | None:
    """The first non-loopback IPv4 address, None without one.

    Connecting a UDP socket only picks the route and source address;
    nothing is sent.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # TEST-NET-1, never reached
            address = probe.getsockname()[0]
    except OSError:
        return None
    if address.startswith("127.") or address == "0.0.0.0":
        return None
    return address


def percentiles(values: Sequence[float]) -> tuple[float, float]:
    """p50 and p99 of values; zeros for none."""
    if not values:
        return 0.0, 0.0
    ordered = sorted(values)

    def at(q: float) -> float:
        return ordered[min(len(ordered) - 1, int(q * len(ordered)))]

    return at(0.5), at(0.99)


def frame_oriented_size(display: DisplayConfig) -> tuple[int, int]:
    """The screen's size turned into a recorded frame's own orientation."""
    width, height = display.size
    if (display.rotation + display.frame_rotation) % 180:
        return height, width
    return width, height


# zm installs the package editable, so its checkout is the code running.
PACKAGE_DIR = Path(__file__).parent


def running_commit() -> str:
    """The commit checked out in PACKAGE_DIR, "unknown" outside git."""
    try:
        return subprocess.run(
            ["git", "-C", str(PACKAGE_DIR), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _version() -> str:
    try:
        return metadata.version("zeitmaschine")
    except metadata.PackageNotFoundError:
        return "unbekannt"


class _Timing:  # pylint: disable=too-few-public-methods
    """Frame intervals, lost frames and loader numbers, logged every
    STATS_PERIOD_S."""

    def __init__(
        self, loader: FrameLoader, lost_frames: LostFrames, now: float
    ) -> None:
        self._loader = loader
        self._lost_frames = lost_frames
        self._since = now
        self._last: float | None = None
        self._intervals: list[float] = []
        self._base = loader.stats()
        # Lost frames and start-up refreshes at the last log.
        self._base_counts = (0, 0)

    def presented(self, now: float) -> None:
        """A frame went to the screen at now."""
        if self._last is not None:
            self._intervals.append(now - self._last)
        self._last = now
        if now - self._since >= STATS_PERIOD_S:
            self._log(now)

    def _log(self, now: float) -> None:
        stats, base = self._loader.stats(), self._base
        lost, startup = self._lost_frames.lost, self._lost_frames.startup
        base_lost, base_startup = self._base_counts
        p50, p99 = percentiles(self._intervals)
        logger.info(
            "last %.0f s: frame interval p50 %.1f ms p99 %.1f ms; %d frames"
            " shown, %d lost at 1x, %d start-up refreshes, lag p50 %.1f p99"
            " %.1f refreshes; %d decodes, p50 %.1f ms p99 %.1f ms; %d errors",
            now - self._since,
            p50 * 1e3,
            p99 * 1e3,
            stats.shown - base.shown,
            lost - base_lost,
            startup - base_startup,
            stats.lag_p50,
            stats.lag_p99,
            stats.decodes - base.decodes,
            stats.decode_p50_s * 1e3,
            stats.decode_p99_s * 1e3,
            stats.errors - base.errors,
        )
        self._since, self._intervals, self._base = now, [], stats
        self._base_counts = (lost, startup)
