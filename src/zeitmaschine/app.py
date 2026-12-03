"""The player: one pass of the loop per display refresh.

The render loop only reads memory: input, director, loader bookkeeping,
drawing. Everything that touches the disk or the network (catalog refresh,
heartbeat, status lines) runs in one background thread.
"""

import json
import logging
import math
import os
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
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
from zeitmaschine.scenes import STATUS_FILE, STATUS_REWRITE_S, Crop, Scene
from zeitmaschine.view import View, ago_text

logger = logging.getLogger(__name__)

WINDOW_SIZE = (540, 960)
HEARTBEAT_FILE = "player-heartbeat.json"
HEARTBEAT_S = 5.0
CATALOG_REFRESH_S = 2.0
STATS_PERIOD_S = 60.0
# Used when the driver does not report the display's refresh rate.
DEFAULT_HZ = 60.0
# Shown for a value that cannot be read.
UNKNOWN = "—"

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
    """What happens once the player has closed its window.

    The Pi's versions start the desktop or power off (step 4.3); on the Mac
    and in tests they only log.
    """

    switch_to_desktop: Callable[[], None]
    shutdown: Callable[[], None]


def log_only_actions() -> Actions:
    """Actions that only log, for the Mac."""
    return Actions(
        switch_to_desktop=lambda: logger.info("desktop requested (E7)"),
        shutdown=lambda: logger.info("shutdown requested (E6)"),
    )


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
        self._loader = FrameLoader(
            self._frame_path,
            jpeg_decoder(*frame_oriented_size(display)),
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
        # Swapped whole by the background thread, read by the render loop.
        self._status_lines: tuple[str, ...] = ()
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
        self._director.set_status_lines(self._status_lines)
        view = self._director.view(t)
        requests = self._director.take_actions()
        info = next(
            (s for s in self._catalog.scenes() if s.id == view.scene_id), None
        )
        frame, crop = self._frame(view, info)
        self._renderer.draw(view, frame, crop)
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
        self._upkeep_thread.join(_JOIN_TIMEOUT_S)
        # Before the desktop action, which needs the buttons free (E7).
        self._source.close()
        self._loader.close()
        self._renderer.close()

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
            logger.info("service action %s: not wired yet", request.name)
        return None

    # Background thread

    def _upkeep(self) -> None:
        """Catalog refresh, status lines and heartbeat, until close()."""
        generations: dict[str, tuple[Scene, int]] = {}
        next_refresh = next_heartbeat = 0.0
        beat_steps: int | None = None
        beats = 0
        while True:
            now = time.monotonic()
            # Nothing that goes wrong here may stop the thread: without it
            # the show would no longer see new frames or report its health.
            try:
                if now >= next_refresh:
                    next_refresh = now + CATALOG_REFRESH_S
                    self._refresh_catalog(generations)
                    self._status_lines = self._read_status()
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
            if self._stop.wait(_UPKEEP_TICK_S):
                return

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

    def _read_status(self) -> tuple[str, ...]:
        """System status for the service screen (E6), in German."""
        try:
            free_text = _gigabytes(shutil.disk_usage(self._data_dir).free)
        except OSError:
            free_text = UNKNOWN
        try:
            # mtime and time.time() are one clock, which need not be confirmed.
            status_age_s = time.time() - (
                (self._data_dir / STATUS_FILE).stat().st_mtime
            )
        except OSError:
            status_age_s = None
        return (
            f"Version {self._version}",
            f"Frei: {free_text}",
            f"Verlorene Frames: {self.lost_frames.lost}",
            f"Netzwerk: {network_address()}",
            *recorder_lines(
                self._catalog.recorder_status,
                status_age_s,
                self._catalog.live_age_s,
            ),
        )


# A few missed rewrites, so a slow tick is not taken for a dead recorder.
_STATUS_STALE_S = 3 * STATUS_REWRITE_S

_RECORDER_STATES = {
    "recording": "nimmt auf",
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


def network_address() -> str:
    """The first non-loopback IPv4 address, or a dash.

    Connecting a UDP socket only picks the route and source address;
    nothing is sent.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # TEST-NET-1, never reached
            address = probe.getsockname()[0]
    except OSError:
        return UNKNOWN
    if address.startswith("127.") or address == "0.0.0.0":
        return UNKNOWN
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
