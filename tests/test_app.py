"""The player loop on the offscreen driver (step 2.4): E6, E7, O1, P1, P2."""

import json
import logging
import os
import subprocess
import time

import numpy as np
import pygame
import pytest
import simplejpeg

from zeitmaschine import app
from zeitmaschine.app import (
    HEARTBEAT_FILE,
    Actions,
    LostFrames,
    Player,
    Refresh,
)
from zeitmaschine.bench import _AtMax, _p1_line, _p1_passed, bench
from zeitmaschine.config import Config
from zeitmaschine.events import Button, RawEvent
from zeitmaschine.frames import Frame
from zeitmaschine.params import Params
from zeitmaschine.renderer import DisplayConfig
from zeitmaschine.scenes import (
    FRAMES_FILE,
    SCENES_DIR,
    Catalog,
    FrameEntry,
    SceneMeta,
    append_frame,
    create_frames_file,
    write_data_version,
    write_scene_meta,
)
from zeitmaschine.view import View

P = Params()
HZ = 60
HALTEN_FRAMES = round(P.service_halten * HZ)
DISPLAY = DisplayConfig(size=(90, 160))
TIMEOUT = 5.0


def wait_until(predicate):
    """Poll until predicate() is true; fail after TIMEOUT."""
    deadline = time.monotonic() + TIMEOUT
    while not predicate():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.001)


class FakeClock:
    """Time that only moves when the player sleeps; one refresh is 1/60 s."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        """The player's pacing; advances the clock.

        Also yields a moment of real time, as vsync would, so the loader's
        workers get to decode.
        """
        self.now += seconds
        time.sleep(0.001)


class ScriptedSource:
    """Input by script: at poll n, the (button, pressed) edges of script[n]."""

    def __init__(self, script=None):
        self.script = script or {}
        self.polls = 0
        self.desktop_requested = False
        self.quit_requested = False
        self.closed = False

    def initially_down(self):
        """Nothing is held at start."""
        return set()

    def poll(self, now):
        """The scripted edges of this poll."""
        edges = self.script.get(self.polls, [])
        self.polls += 1
        return [RawEvent(b, pressed, False, now) for b, pressed in edges]

    def close(self):
        """Remembers that the player closed it."""
        self.closed = True


def hold(button, at, frames):
    """Script edges: button pressed at poll at, released frames later."""
    return {at: [(button, True)], at + frames: [(button, False)]}


def open_service_script(at=0):
    """Both scene buttons held until the service mode opens (E6)."""
    end = at + HALTEN_FRAMES + 1
    return {
        at: [(Button.PREV, True), (Button.NEXT, True)],
        end: [(Button.PREV, False), (Button.NEXT, False)],
    }


def confirm_script(entry):
    """Open the service mode, then select menu entry number entry and
    confirm it with Ja (E6)."""
    script = open_service_script()
    poll = HALTEN_FRAMES + 10
    presses = [Button.FORWARD] * entry
    for button in [*presses, Button.PLAY, Button.FORWARD, Button.PLAY]:
        script |= hold(button, poll, 1)
        poll += 2
    return script


def write_scene(data_dir, slug, frames):
    """A scene of small JPEGs, written with the format writers."""
    scene_dir = data_dir / SCENES_DIR / slug
    scene_dir.mkdir(parents=True)
    write_scene_meta(
        scene_dir, SceneMeta(title=slug, live=False, interval_s=10.0)
    )
    write_frames(scene_dir, frames)


def write_frames(scene_dir, frames):
    """A new frames.csv with that many frames, and their JPEGs."""
    create_frames_file(scene_dir)
    for index in range(frames):
        pixels = np.full((36, 64, 3), index * 255 // frames, np.uint8)
        name = f"{index:06d}.jpg"
        (scene_dir / name).write_bytes(simplejpeg.encode_jpeg(pixels))
        append_frame(
            scene_dir, FrameEntry(index, name, index * 10.0, None, False, False)
        )


@pytest.fixture(name="data_dir")
def fixture_data_dir(tmp_path):
    """Two short scenes."""
    write_data_version(tmp_path)
    write_scene(tmp_path, "a", 90)
    write_scene(tmp_path, "b", 20)
    return tmp_path


@pytest.fixture(autouse=True)
def fixture_no_network(monkeypatch):
    """The service screen's address lookup stays off the network."""
    monkeypatch.setattr(app, "network_address", lambda: app.UNKNOWN)


@pytest.fixture(name="fast_upkeep")
def fixture_fast_upkeep(monkeypatch):
    """The background thread ticks, refreshes and beats every 10 ms."""
    for name in ("_UPKEEP_TICK_S", "CATALOG_REFRESH_S", "HEARTBEAT_S"):
        monkeypatch.setattr(app, name, 0.01)


def heartbeat_time(data_dir):
    """The monotonic time of the heartbeat, once there is one."""
    path = data_dir / HEARTBEAT_FILE
    wait_until(path.exists)
    return json.loads(path.read_text())["monotonic"]


def heartbeat_of(player, data_dir):
    """The next heartbeat after one more refresh."""
    path = data_dir / HEARTBEAT_FILE
    before = path.read_text() if path.exists() else None
    player.step()
    wait_until(lambda: path.exists() and path.read_text() != before)
    return json.loads(path.read_text())


@pytest.fixture(name="calls")
def fixture_calls():
    """Names of the actions the player called, in order."""
    return []


@pytest.fixture(name="make_player")
def fixture_make_player(data_dir, calls):
    """Makes players on a fake clock; closes them and SDL afterwards."""
    players = []

    def make(source):
        clock = FakeClock()
        actions = Actions(
            switch_to_desktop=lambda: calls.append("desktop"),
            shutdown=lambda: calls.append("shutdown"),
        )
        player = Player(
            Config(data_dir),
            Catalog(data_dir),
            DISPLAY,
            source,
            actions,
            clock=clock,
            sleep=clock.sleep,
        )
        players.append(player)
        return player

    yield make
    for player in players:
        player.close()
    pygame.quit()


def test_loop_plays_scrubs_and_switches_scenes_for_300_frames(
    make_player, data_dir, fast_upkeep
):  # pylint: disable=unused-argument
    # The preview of scene a ends at frame 180; then Forward, then Next.
    script = hold(Button.FORWARD, 200, 30) | hold(Button.NEXT, 260, 5)
    player = make_player(ScriptedSource(script))

    refreshes = [player.step() for _ in range(300)]
    wait_until((data_dir / HEARTBEAT_FILE).exists)
    player.close()

    frames_a = [r.view.frame for r in refreshes if r.view.scene_id == "a"]
    assert max(frames_a) > 0
    assert refreshes[-1].view.scene_id == "b"
    assert any(r.frame is not None for r in refreshes)
    heartbeat = json.loads((data_dir / HEARTBEAT_FILE).read_text())
    assert heartbeat["pid"] == os.getpid()


def test_o1_mouse_cursor_is_hidden(make_player):
    make_player(ScriptedSource())

    assert not pygame.mouse.get_visible()


def test_e6_service_screen_shows_the_status_lines(make_player, data_dir):
    player = make_player(ScriptedSource(open_service_script()))
    views = [player.step().view]
    # The background thread sets the status lines before the heartbeat.
    deadline = time.monotonic() + 5.0
    while not (data_dir / HEARTBEAT_FILE).exists():
        assert time.monotonic() < deadline
        time.sleep(0.01)

    views += [player.step().view for _ in range(HALTEN_FRAMES + 1)]

    lines = views[-1].service.lines
    assert [line.split()[0] for line in lines] == [
        "Szenen:",
        "Version",
        "Frei:",
        "Verlorene",
        "Netzwerk:",
        "Recorder-Status",
    ]
    assert lines[-2] == f"Netzwerk: {app.UNKNOWN}"


def _escape(source, player):
    for _ in range(10):
        player.step()
    source.desktop_requested = True


def _window_closed(source, player):
    for _ in range(10):
        player.step()
    source.quit_requested = True


def _confirm(entry):
    def script(source, _player):
        source.script = confirm_script(entry)

    return script


@pytest.mark.parametrize(
    ("request_it", "expected"),
    [
        pytest.param(_escape, ["desktop"], id="e7-escape"),
        pytest.param(_confirm(8), ["desktop"], id="e7-desktop-entry"),
        pytest.param(_confirm(7), ["shutdown"], id="e6-shutdown-entry"),
        pytest.param(_window_closed, [], id="window-closed"),
    ],
)
def test_e6_e7_a_request_ends_the_loop_and_calls_its_action(
    make_player, calls, request_it, expected
):
    source = ScriptedSource()
    player = make_player(source)
    request_it(source, player)

    player.run()

    assert player.done
    assert calls == expected
    assert source.polls < 3 * HALTEN_FRAMES
    assert source.closed


def test_p1_p2_bench_reports_pass_or_fail_lines(data_dir):
    clock = FakeClock()
    try:
        result = bench(
            Config(data_dir),
            Catalog(data_dir),
            DISPLAY,
            p1_seconds=1.0,
            p2_seconds=0.5,
            scene_id="b",
            clock=clock,
            sleep=clock.sleep,
        )
    finally:
        pygame.quit()

    p1, p2, interval, _ = result.lines
    assert p1.startswith(("P1 PASS: ", "P1 FAIL: "))
    assert p2.startswith(("P2 PASS: ", "P2 FAIL: ", "P2 NOT MEASURED "))
    assert interval.startswith("frame interval p50 16.7 ms")
    assert result.passed == ("PASS" in p1 and "PASS" in p2)


def test_bench_reports_ram_cache_and_the_decoded_frames_that_fit(data_dir):
    clock = FakeClock()
    try:
        result = bench(
            Config(data_dir, cache_mb=1),
            Catalog(data_dir),
            DISPLAY,
            p1_seconds=0.1,
            p2_seconds=0.1,
            scene_id="b",
            clock=clock,
            sleep=clock.sleep,
        )
    finally:
        pygame.quit()

    # The 64x36 frames are smaller than the display: decoded whole, RGB.
    fit = 2**20 // (64 * 36 * 3)
    assert result.lines[-1].startswith("RAM ")
    assert f"cache_mb 1: {fit} decoded frames" in result.lines[-1]
    assert result.lines[-1].endswith("the scene has 20")


def test_the_bench_player_keeps_its_background_upkeep_running(data_dir, caplog):
    clock = FakeClock()
    # The upkeep's first pass runs as the player starts; close() waits for it.
    with caplog.at_level(logging.ERROR, logger="zeitmaschine.app"):
        try:
            bench(
                Config(data_dir),
                Catalog(data_dir),
                DISPLAY,
                p1_seconds=0.1,
                p2_seconds=0.1,
                scene_id="b",
                clock=clock,
                sleep=clock.sleep,
            )
        finally:
            pygame.quit()

    assert "background upkeep failed" not in caplog.text


def test_e6_other_service_actions_only_log_and_play_on(
    make_player, calls, caplog
):
    # Entry 6: Pi neu starten.
    player = make_player(ScriptedSource(confirm_script(6)))

    with caplog.at_level(logging.INFO, logger="zeitmaschine.app"):
        for _ in range(HALTEN_FRAMES + 60):
            player.step()

    assert not player.done
    assert calls == []
    assert "service action REBOOT" in caplog.text


def test_heartbeat_stops_while_the_render_loop_stalls_and_resumes_with_it(
    make_player, data_dir, fast_upkeep
):  # pylint: disable=unused-argument
    player = make_player(ScriptedSource())
    player.step()
    first = heartbeat_time(data_dir)

    time.sleep(0.2)  # twenty heartbeat periods without a refresh
    stalled = heartbeat_time(data_dir)
    player.step()

    assert stalled == first
    wait_until(lambda: heartbeat_time(data_dir) != first)


def test_no_heartbeat_before_the_first_frame(
    make_player, data_dir, fast_upkeep
):  # pylint: disable=unused-argument
    player = make_player(ScriptedSource())

    time.sleep(0.2)  # twenty heartbeat periods before the first refresh
    assert not (data_dir / HEARTBEAT_FILE).exists()
    player.step()

    wait_until((data_dir / HEARTBEAT_FILE).exists)
    assert json.loads((data_dir / HEARTBEAT_FILE).read_text())["beats"] == 1


@pytest.fixture(name="checkout")
def fixture_checkout(tmp_path, monkeypatch):
    """A git repo with one commit as the package's checkout; its HEAD."""
    repo = tmp_path / "checkout"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run(
        [*git, "commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "one"],
        check=True,
    )
    monkeypatch.setattr(app, "PACKAGE_DIR", repo)
    return subprocess.run(
        [*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()


def test_heartbeat_names_the_commit_and_start_of_the_running_player(
    make_player, data_dir, fast_upkeep, checkout
):  # pylint: disable=unused-argument
    before = time.time()
    player = make_player(ScriptedSource())
    first = heartbeat_of(player, data_dir)

    second = heartbeat_of(player, data_dir)

    assert first["commit"] == second["commit"] == checkout
    assert before <= first["started"] == second["started"] <= time.time()
    assert second["beats"] == first["beats"] + 1


def test_player_outside_git_beats_with_commit_unknown(
    make_player, data_dir, fast_upkeep, tmp_path, monkeypatch
):  # pylint: disable=unused-argument
    export = tmp_path / "export"
    export.mkdir()
    monkeypatch.setattr(app, "PACKAGE_DIR", export)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))

    player = make_player(ScriptedSource())

    assert app.running_commit() == "unknown"
    assert heartbeat_of(player, data_dir)["commit"] == "unknown"


def test_upkeep_thread_survives_an_exception(
    make_player, data_dir, fast_upkeep, monkeypatch
):  # pylint: disable=unused-argument
    write = app.write_heartbeat
    attempts = []

    def fails_once(path, *args):
        attempts.append(path)
        if len(attempts) == 1:
            raise OSError("disk full")
        write(path, *args)

    monkeypatch.setattr(app, "write_heartbeat", fails_once)
    make_player(ScriptedSource()).step()

    heartbeat_time(data_dir)
    assert len(attempts) >= 2


def test_a_reread_frame_list_makes_the_loader_forget_the_scene(
    make_player, data_dir, fast_upkeep, monkeypatch
):  # pylint: disable=unused-argument
    forgotten = []
    monkeypatch.setattr(
        app.FrameLoader,
        "forget",
        lambda _, scene_id: forgotten.append(scene_id),
    )
    make_player(ScriptedSource()).step()
    heartbeat_time(data_dir)  # the catalog was read once

    scene_dir = data_dir / SCENES_DIR / "b"
    (scene_dir / FRAMES_FILE).unlink()
    write_frames(scene_dir, 10)

    wait_until(lambda: forgotten == ["b"])


def _refreshes(rows, speed=P.grund_fps):
    """Refreshes from (time in display periods, wanted, shown or None)."""
    return [
        Refresh(
            t / HZ,
            View(scene_id="a", frame=wanted, speed=speed),
            None if shown is None else Frame("a", shown, 1, 1, None, 3),
        )
        for t, wanted, shown in rows
    ]


@pytest.mark.parametrize(
    ("refreshes", "expected"),
    [
        pytest.param(
            _refreshes([(0, 0, 0), (1, 1, 1), (2, 2, 1), (3, 3, None)]),
            {"wrong": 2},
            id="fallback-and-miss-at-1x",
        ),
        pytest.param(
            _refreshes([(0, 0, 0), (1, 1, 1), (2, 4, 4)]),
            {"skipped": 2},
            id="skipped",
        ),
        pytest.param(
            _refreshes([(0, 0, 0), (1, 1, 1), (3, 2, 2)]),
            {"judder": 1},
            id="judder",
        ),
        # Z14: the loader holds the last frame until frame 0 is decoded.
        pytest.param(
            _refreshes(
                [(0, 10, 10), (1, 11, 11), (2, 0, 11), (3, 0, 11), (4, 1, 1)]
            ),
            {"startup": 2, "longest_startup": 2},
            id="start-up-after-loop-restart",
        ),
        # STARTUP_MAX_S is 15 display periods; t 2.25 to 17 are start-up.
        # The jump is a quarter period late, so no refresh lies on the
        # boundary, where float rounding would decide.
        pytest.param(
            _refreshes(
                [(0, 10, 10), (1, 11, 11), (2.25, 0, 11)]
                + [(t, 0, 11) for t in range(3, 20)]
                + [(20, 1, 1)]
            ),
            {"startup": 16, "longest_startup": 16, "wrong": 2},
            id="start-up-past-startup-max-is-lost",
        ),
        pytest.param(
            _refreshes([(t, t // 2, None) for t in range(20)]),
            {"startup": 16, "longest_startup": 16, "wrong": 4},
            id="loader-that-never-delivers-is-lost",
        ),
        pytest.param(
            _refreshes([(0, 0, None), (1, 8, 0), (2, 16, 0)], speed=100.0),
            {},
            id="scrubbing",
        ),
    ],
)
def test_p1_lost_frames_count_only_what_is_lost_at_1x(refreshes, expected):
    lost_frames = LostFrames(P.grund_fps, 1 / HZ)

    for refresh in refreshes:
        lost_frames.add(refresh)

    counts = {
        name: getattr(lost_frames, name)
        for name in ("wrong", "skipped", "judder", "startup", "longest_startup")
    }
    assert counts == dict.fromkeys(counts, 0) | expected
    assert lost_frames.lost == sum(
        expected.get(name, 0) for name in ("wrong", "skipped", "judder")
    )


def _short_p1():
    one_x = LostFrames(P.grund_fps, 1 / HZ)
    for refresh in _refreshes([(0, 0, 0), (1, 0, 0), (2, 1, 1)]):
        one_x.add(refresh)
    return _p1_line(one_x, 20.0), _p1_passed(one_x, 20.0)


def _short_p2():
    frame_count = 100
    at_max = _AtMax(P, frame_count, 1 / HZ, 5.0)
    speed = P.spul_max(frame_count) * P.grund_fps
    refreshes = _refreshes([(t, 10 * t, 10 * t) for t in range(4)], speed)
    for previous, refresh in zip(refreshes, refreshes[1:]):
        at_max.add(refresh, previous)
    return at_max.line("scene too short to reach SPUL_MAX"), at_max.passed


@pytest.mark.parametrize(
    ("measure", "prefix"),
    [
        (_short_p1, "P1 NOT MEASURED (player ended): "),
        (_short_p2, "P2 NOT MEASURED (scene too short to reach SPUL_MAX): "),
    ],
    ids=["p1", "p2"],
)
def test_p1_p2_a_stretch_shorter_than_asked_is_not_measured_and_fails(
    measure, prefix
):
    line, passed = measure()

    assert line.startswith(prefix)
    assert not passed
