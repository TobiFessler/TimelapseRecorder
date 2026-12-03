"""zm install, update, rollback and mode (step 4.3), E7 included.

zm runs as it is, in bash, with fake system commands first on PATH
(tests/zm_fakes.py) and ZM_ROOT pointing at a fake root with /etc,
/boot/firmware and /proc. The installation's user is xstage, never pi.
"""

import copy
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
import zm_fakes

PROJECT = Path(__file__).parents[1]
USER = "xstage"
OLD_HEAD, NEW_HEAD = "a" * 40, "b" * 40
ORIGIN = "https://github.com/xstageproject/TimelapseRecorder.git"
BLOCK_BEGIN = "# BEGIN zeitmaschine (written by zm, do not edit)"
BLOCK_END = "# END zeitmaschine"
DISABLED = "# disabled by zm: "
# What the old installation's README told people to put in config.txt,
# trailing blanks and "sudo " included, then the spelling config.txt
# really uses.
OLD_LINES = [
    'sudo dtoverlay gpio-key gpio=2 keycode=30 label="a" gpio_pull=2 ',
    'sudo dtoverlay gpio-key gpio=3 keycode=31 label="s" gpio_pull=2',
    'sudo dtoverlay gpio-key gpio=4 keycode=32 label="d" gpio_pull=2',
    'sudo dtoverlay gpio-key gpio=17 keycode=17 label="w" gpio_pull=2 ',
    'sudo dtoverlay gpio-key gpio=27 keycode=18 label="e" gpio_pull=2',
    'sudo dtoverlay gpio-key gpio=22 keycode=1 label="Esc" gpio_pull=2',
    'sudo dtoverlay gpio-key gpio=10 keycode=408 label="reboot" gpio_pull=2',
    'dtoverlay=gpio-key,gpio=22,keycode=1,label="Esc",gpio_pull=2',
]
OTHER_LINES = [
    "# http://rptl.io/configtxt",
    "dtparam=audio=on",
    "#dtoverlay=gpio-key,gpio=26,keycode=57",
    "camera_auto_detect=1",
    "",
    "[all]",
]
OLD_CONFIG = "\n".join(OTHER_LINES + OLD_LINES) + "\n"
FIVE_BUTTONS = [
    "dtoverlay=gpio-key,gpio=2,keycode=30,label=a",
    "dtoverlay=gpio-key,gpio=3,keycode=31,label=s",
    "dtoverlay=gpio-key,gpio=4,keycode=32,label=d",
    "dtoverlay=gpio-key,gpio=17,keycode=17,label=w",
    "dtoverlay=gpio-key,gpio=27,keycode=18,label=e",
]
OLD_AUTOSTART = "[Desktop Entry]\nExec=python3 timelapse.py\n"
TRIXIE = (
    'PRETTY_NAME="Debian GNU/Linux 13 (trixie)"\nVERSION_ID="13"\n'
    "VERSION_CODENAME=trixie\nID=debian\n"
)
BOOKWORM = (
    'PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nVERSION_ID="12"\n'
    "VERSION_CODENAME=bookworm\nID=debian\n"
)
UNITS = [
    "zeitmaschine.target",
    "zeitmaschine-player.service",
    "zeitmaschine-recorder.service",
    "zeitmaschine-watcher.service",
    "zeitmaschine-desktop.service",
    "zeitmaschine-festival.service",
]
SERVICES = ["zeitmaschine-player.service", "zeitmaschine-recorder.service"]
FESTIVAL_RUNNING = [
    "multi-user.target",
    "zeitmaschine.target",
    "zeitmaschine-player.service",
    "zeitmaschine-recorder.service",
]


@dataclass(frozen=True)
class Run:
    """One zm run: exit code, output and the fake commands it called."""

    code: int
    out: str
    err: str
    calls: list[list[str]]


class Pi:  # pylint: disable=too-many-instance-attributes
    """A Trixie Pi in top: fake root, home, checkout and PATH."""

    def __init__(self, top):
        self.root = top / "root"
        self.home = top / "home" / USER
        self.repo = top / "repo"
        self.config_txt = self.root / "boot/firmware/config.txt"
        self.autostart = self.root / "etc/xdg/autostart/timelapse.desktop"
        self.data_dir = self.home / "zeitmaschine-data"
        self.venvs = self.home / ".local/share/zeitmaschine/venvs"
        self.previous = self.repo / ".git/zm-previous-head"
        self._log = top / "calls.log"
        self._state = top / "state.json"
        self._bin = top / "bin"
        lock = (PROJECT / "requirements.lock").read_text(encoding="utf-8")
        self.state = {
            "uid": "1000",
            "user": USER,
            "home": str(self.home),
            "groups": [USER, "sudo"],
            "arch": "aarch64",
            "dpkg_arch": "arm64",
            "python": "3.13.5",
            "timezone": "Europe/Berlin",
            "packages": ["git"],
            "failing": [],
            "pip_fails": "",
            "broken": [],
            "enabled": [],
            "active": ["multi-user.target", "graphical.target"],
            "default": "graphical.target",
            "player": "beats",
            "first_frame_sleeps": 0,
            "player_commit": None,
            "life": None,
            "nrestarts": 0,
            "heartbeat": str(self.data_dir / "player-heartbeat.json"),
            "head": OLD_HEAD,
            "upstream": OLD_HEAD,
            "tracking": "origin/main",
            "locks": {OLD_HEAD: lock, NEW_HEAD: lock + "# newer\n"},
            "changed": [],
            "dirty": False,
            "branch": "main",
            "origin": ORIGIN,
        }
        self.env = {
            "PATH": f"{self._bin}:/usr/bin:/bin",
            "HOME": str(self.home),
            "USER": USER,
            "LANG": "C",
            "ZM_ROOT": str(self.root),
            "ZM_FAKE_LOG": str(self._log),
            "ZM_FAKE_STATE": str(self._state),
        }

    def create(self):
        """The files of a fresh Pi with the old installation's leftovers."""
        for path, text in [
            (self.root / "etc/os-release", TRIXIE),
            (self.config_txt, OLD_CONFIG),
            (self.root / "proc/meminfo", "MemTotal: 3884136 kB\n"),
            (self.autostart, OLD_AUTOSTART),
        ]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.home.mkdir(parents=True)
        (self.repo / ".git").mkdir(parents=True)
        shutil.copy2(PROJECT / "zm", self.repo / "zm")
        shutil.copytree(PROJECT / "deploy", self.repo / "deploy")
        shutil.copy2(PROJECT / "requirements.lock", self.repo)
        self._log.touch()
        zm_fakes.install(self._bin)
        return self

    def zm(self, *args, env=None):
        """Run zm with the state as it is now."""
        self._state.write_text(json.dumps(self.state), encoding="utf-8")
        start = len(self._log.read_text(encoding="utf-8").splitlines())
        result = subprocess.run(
            [str(self.repo / "zm"), *args],
            env=self.env | (env or {}),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        self.state = json.loads(self._state.read_text(encoding="utf-8"))
        lines = self._log.read_text(encoding="utf-8").splitlines()[start:]
        return Run(
            result.returncode,
            result.stdout,
            result.stderr,
            [line.split(zm_fakes.SEPARATOR) for line in lines],
        )

    def current_venv(self):
        """Where venvs/current points."""
        return (self.venvs / "current").readlink()

    def files(self):
        """Every file under the fake root, home and checkout, with content."""
        return {
            path: path.read_bytes() if path.is_file() else None
            for top in (self.root, self.home, self.repo)
            for path in sorted(top.rglob("*"))
        }


@pytest.fixture(name="new_pi")
def fixture_new_pi(tmp_path):
    """A fresh Pi."""
    return Pi(tmp_path).create()


@pytest.fixture(name="installed", scope="module")
def fixture_installed(tmp_path_factory):
    """A Pi after zm install, kept as a copy, and its state."""
    top = tmp_path_factory.mktemp("installed")
    pi = Pi(top / "pi").create()
    assert pi.zm("install").code == 0
    shutil.copytree(top / "pi", top / "copy", symlinks=True)
    return top, pi.state


@pytest.fixture(name="pi")
def fixture_pi(installed):
    """A Pi after zm install, the player running in festival mode.

    Restored from the copy to the same path: the files name their paths.
    """
    top, state = installed
    shutil.rmtree(top / "pi")
    shutil.copytree(top / "copy", top / "pi", symlinks=True)
    pi = Pi(top / "pi")
    pi.state = copy.deepcopy(state) | {"active": list(FESTIVAL_RUNNING)}
    return pi


def changes_something(call):
    """A call that changes the system, as opposed to only asking it."""
    name, *args = call
    if name in ("sudo", "apt-get", "usermod", "mv"):
        return True
    if name == "systemctl":
        return args[0] not in ("is-enabled", "is-active", "get-default", "show")
    if name == "git":
        return args[2] in ("pull", "reset")
    if name == "python3":
        return "venv" in args
    if name == "venv-python":
        python_cli = args[:2] == ["-m", "zeitmaschine"]
        return "install" in args or python_cli and "--dry-run" not in args
    return False


def is_migrate(call):
    """python -m zeitmaschine migrate, which changes nothing twice."""
    return call[:4] == ["venv-python", "-m", "zeitmaschine", "migrate"]


def first(calls, *prefix):
    """Index of the first call starting with prefix."""
    return next(
        i for i, call in enumerate(calls) if call[: len(prefix)] == [*prefix]
    )


def block_of(lines):
    """The lines between zm's markers."""
    return lines[lines.index(BLOCK_BEGIN) + 1 : lines.index(BLOCK_END)]


def test_install_checks_first_then_runs_its_steps_in_order(new_pi):
    run = new_pi.zm("install")

    assert run.code == 0, run.err
    calls = run.calls
    steps = [
        first(calls, "uname"),
        first(calls, "python3", "--version"),
        first(calls, "apt-get", "install"),
        first(calls, "python3", "-m", "venv", "--system-site-packages"),
        first(calls, "venv-python", "-m", "pip", "install", "--require-hashes"),
        first(calls, "venv-python", "-m", "pip", "install", "--no-deps"),
        first(calls, "usermod", "-aG", "video,render,input", USER),
        first(calls, "sudo", "cp", "-p", str(new_pi.config_txt)),
        first(calls, "sudo", "mv", f"{new_pi.config_txt}.zm-new"),
        # The boot partition is vfat: on the card before a power cut.
        first(calls, "sudo", "sync", "-f", str(new_pi.config_txt)),
        first(calls, "sudo", "mv", str(new_pi.autostart)),
        first(calls, "venv-python", "-m", "zeitmaschine", "migrate"),
        first(calls, "sudo", "systemctl", "daemon-reload"),
        first(calls, "systemctl", "enable"),
        first(calls, "systemctl", "set-default", "zeitmaschine.target"),
    ]
    assert steps == sorted(steps)
    assert not any(changes_something(call) for call in calls[: steps[1]])


@pytest.mark.parametrize(
    "change, found",
    [
        pytest.param({"arch": "armv7l"}, "armv7l kernel", id="32-bit-kernel"),
        pytest.param(
            {"dpkg_arch": "armhf"}, "armhf packages", id="32-bit-on-64-bit"
        ),
        pytest.param({"python": "3.11.2"}, "Python 3.11.2", id="python-3.11"),
        pytest.param(
            {"os": BOOKWORM}, "Debian GNU/Linux 12 (bookworm)", id="bookworm"
        ),
    ],
)
def test_preflight_refuses_another_system_in_one_line_changing_nothing(
    new_pi, change, found
):
    if "os" in change:
        (new_pi.root / "etc/os-release").write_text(change.pop("os"))
    new_pi.state |= change
    before = new_pi.files()

    run = new_pi.zm("install")

    assert run.code != 0
    assert len(run.err.splitlines()) == 1
    assert found in run.err
    assert "fresh Raspberry Pi OS 64-bit Trixie" in run.err
    assert "Bookworm's Python 3.11" in run.err
    assert new_pi.files() == before
    assert not any(changes_something(call) for call in run.calls)


@pytest.mark.parametrize(
    "change, config_toml, warning",
    [
        pytest.param(
            {"timezone": "Etc/UTC"},
            None,
            "the time zone is Etc/UTC, not Europe/Berlin",
            id="time-zone",
        ),
        pytest.param(
            {},
            "[loader]\ncache_mb = 2_048  # a lot\n",
            "cache_mb = 2048 is more than a quarter of the RAM (3793 MB)",
            id="cache-over-a-quarter-of-the-ram",
        ),
    ],
)
def test_preflight_warns_but_installs(new_pi, change, config_toml, warning):
    new_pi.state |= change
    if config_toml is not None:
        new_pi.data_dir.mkdir()
        (new_pi.data_dir / "config.toml").write_text(config_toml)

    run = new_pi.zm("install")

    assert run.code == 0, run.err
    assert warning in run.err


def test_e7_config_txt_block_has_only_the_five_buttons(pi):
    lines = pi.config_txt.read_text().splitlines()

    gpio_lines = [line for line in block_of(lines) if "gpio-key" in line]
    assert gpio_lines == FIVE_BUTTONS


def test_config_txt_old_gpio_key_lines_are_disabled_after_a_backup(pi):
    lines = pi.config_txt.read_text().splitlines()
    outside = lines[: lines.index(BLOCK_BEGIN)]
    assert outside == OTHER_LINES + [DISABLED + line for line in OLD_LINES]
    backups = list(pi.config_txt.parent.glob("config.txt.zm-backup-*"))
    assert [backup.read_text() for backup in backups] == [OLD_CONFIG]


@pytest.mark.parametrize(
    "markers",
    [
        pytest.param([BLOCK_END, BLOCK_BEGIN], id="end-before-begin"),
        pytest.param([BLOCK_BEGIN], id="begin-only"),
        pytest.param([BLOCK_END], id="end-only"),
        pytest.param([BLOCK_BEGIN, BLOCK_BEGIN, BLOCK_END], id="nested"),
        pytest.param([BLOCK_BEGIN, BLOCK_END] * 2, id="two-blocks"),
    ],
)
def test_install_refuses_a_broken_block_in_one_line_changing_nothing(
    new_pi, markers
):
    lines = [line for marker in markers for line in (marker, "keep")]
    new_pi.config_txt.write_text(OLD_CONFIG + "\n".join(lines) + "\n")
    before = new_pi.files()

    run = new_pi.zm("install")

    assert run.code != 0
    assert run.err.splitlines() == [run.err.strip()]
    assert "broken zeitmaschine block" in run.err
    assert new_pi.files() == before
    assert not any(changes_something(call) for call in run.calls)


def test_install_again_changes_nothing(new_pi):
    assert new_pi.zm("install").code == 0
    before = new_pi.files()

    run = new_pi.zm("install")

    assert run.code == 0, run.err
    assert new_pi.files() == before
    changing = [c for c in run.calls if changes_something(c)]
    assert [c for c in changing if not is_migrate(c)] == []


@pytest.mark.parametrize(
    "env, state",
    [
        pytest.param({}, {}, id="as-the-user"),
        pytest.param(
            {"SUDO_USER": USER, "USER": "root", "HOME": "/root"},
            {"uid": "0"},
            id="under-sudo",
        ),
    ],
)
def test_units_are_rendered_for_the_invoking_user_never_pi(new_pi, env, state):
    new_pi.state |= state

    assert new_pi.zm("install", env=env).code == 0

    unit_dir = new_pi.root / "etc/systemd/system"
    texts = {name: (unit_dir / name).read_text() for name in UNITS}
    for name in ("player", "recorder", "watcher"):
        text = texts[f"zeitmaschine-{name}.service"]
        assert f"User={USER}\n" in text
        venv = new_pi.venvs / "current"
        assert f"{venv}/bin/python -m zeitmaschine" in text
        assert f"--data-dir {new_pi.data_dir}\n" in text
    rule = new_pi.root / "etc/polkit-1/rules.d/50-zeitmaschine.rules"
    entry = new_pi.home / "Desktop/zeitmaschine-starten.desktop"
    texts |= {"rule": rule.read_text(), "entry": entry.read_text()}
    assert f'subject.user !== "{USER}"' in texts["rule"]
    for text in texts.values():
        assert "@" not in text
        assert "/home/new_pi" not in text
        assert "User=new_pi" not in text


def test_old_autostart_is_renamed_and_zm_mode_desktop_keeps_it_so(pi):
    assert pi.zm("mode", "desktop").code == 0

    assert not pi.autostart.exists()
    disabled = pi.autostart.with_name("timelapse.desktop.disabled-by-zm")
    assert disabled.read_text() == OLD_AUTOSTART


def venvs(pi):
    """The venv directories, without the current link."""
    return sorted(path for path in pi.venvs.iterdir() if not path.is_symlink())


def test_update_builds_then_stops_switches_migrates_starts_and_checks(pi):
    pi.state["upstream"] = NEW_HEAD
    before = pi.current_venv()

    run = pi.zm("update")

    assert run.code == 0, run.err
    calls = run.calls
    steps = [
        first(calls, "git", "-C", str(pi.repo), "pull", "--ff-only"),
        first(calls, "venv-python", "-m", "pip", "install", "--require-hashes"),
        first(calls, "systemctl", "stop", *SERVICES),
        first(calls, "mv", "-T"),
        first(calls, "venv-python", "-m", "zeitmaschine", "migrate"),
        first(calls, "systemctl", "start", "zeitmaschine-recorder.service"),
        first(calls, "systemctl", "start", "zeitmaschine-player.service"),
    ]
    assert steps == sorted(steps)
    assert pi.state["head"] == NEW_HEAD
    assert pi.current_venv() != before
    assert pi.previous.read_text() == f"{OLD_HEAD} {NEW_HEAD} {before}\n"


def test_update_with_an_unchanged_lock_keeps_the_venv_and_runs_no_pip(pi):
    pi.state["upstream"] = NEW_HEAD
    pi.state["locks"][NEW_HEAD] = pi.state["locks"][OLD_HEAD]
    before = pi.current_venv()

    run = pi.zm("update")

    assert run.code == 0, run.err
    assert pi.current_venv() == before
    assert not [call for call in run.calls if "pip" in call]


def test_update_keeps_the_venv_before_and_deletes_older_ones(pi):
    newest = "c" * 40
    pi.state["locks"][newest] = pi.state["locks"][NEW_HEAD] + "# newest\n"
    pi.state["upstream"] = NEW_HEAD
    assert pi.zm("update").code == 0
    before = pi.current_venv()
    pi.state["upstream"] = newest

    assert pi.zm("update").code == 0

    assert venvs(pi) == sorted([before, pi.current_venv()])


def test_update_with_a_failed_health_check_rolls_back_without_pip(pi):
    pi.state |= {"upstream": NEW_HEAD, "player": "silent"}
    before = pi.current_venv()

    run = pi.zm("update")

    assert run.code != 0
    assert f"Rolled back to {OLD_HEAD}" in run.err
    assert pi.state["head"] == OLD_HEAD
    assert pi.current_venv() == before
    calls = run.calls
    started = first(calls, "systemctl", "start", "zeitmaschine-player.service")
    back = first(calls, "git", "-C", str(pi.repo), "reset", "--keep", OLD_HEAD)
    after = calls[back:]
    assert started < back
    assert first(after, "systemctl", "start", "zeitmaschine-player.service")
    assert not [call for call in after if "pip" in call]


@pytest.mark.parametrize(
    "change, reason",
    [
        pytest.param(
            {"player_commit": OLD_HEAD},
            f"the heartbeat names commit {OLD_HEAD} (started ",
            id="runs-the-old-commit",
        ),
        pytest.param(
            {"player_commit": "unknown"},
            "the heartbeat names commit unknown (started ",
            id="cannot-read-its-commit",
        ),
        pytest.param({"player": "crashes"}, "did not go on", id="crash-loop"),
        pytest.param(
            {"player": "restarted"},
            "systemd restarted zeitmaschine-player.service during the check",
            id="restarted-between-beats",
        ),
        pytest.param(
            {"player": "early"},
            f"the heartbeat of {NEW_HEAD} says started ",
            id="started-before-the-update",
        ),
    ],
)
def test_update_rolls_back_unless_the_new_player_beats_on(pi, change, reason):
    pi.state |= {"upstream": NEW_HEAD} | change

    run = pi.zm("update")

    assert run.code != 0
    assert reason in run.err
    assert f"Rolled back to {OLD_HEAD}" in run.err
    assert pi.state["head"] == OLD_HEAD


def test_update_takes_a_third_beat_at_the_end_of_the_check(pi):
    # zm polls, then sleeps 2 s and polls 15 times: a first frame at the
    # 13th sleep makes the third beat come at the last poll.
    pi.state |= {"upstream": NEW_HEAD, "first_frame_sleeps": 13}

    run = pi.zm("update")

    assert run.code == 0, run.err
    assert pi.state["head"] == NEW_HEAD


def test_a_pip_failing_half_way_leaves_the_running_venv_and_version(pi):
    pi.state |= {"upstream": NEW_HEAD, "pip_fails": "# newer"}
    before = pi.current_venv()
    kept = venvs(pi)

    run = pi.zm("update")

    assert run.code != 0
    assert "pip could not install" in run.err
    assert pi.state["head"] == OLD_HEAD
    assert pi.current_venv() == before
    assert venvs(pi) == kept


@pytest.mark.parametrize(
    "broken, failed",
    [
        pytest.param(
            ["git reset"], f"git reset --keep {OLD_HEAD} failed", id="reset"
        ),
        pytest.param(
            ["systemctl start"], "a service did not start", id="start"
        ),
    ],
)
def test_a_failing_automatic_rollback_gives_the_reason_and_what_failed(
    pi, broken, failed
):
    pi.state |= {"upstream": NEW_HEAD, "failing": ["migrate"]}
    pi.state["broken"] = broken

    run = pi.zm("update")

    assert run.code != 0
    assert run.err.splitlines()[-1] == (
        f"zm: update failed: migrate failed. Going back to {OLD_HEAD}"
        f" failed too: {failed}"
    )


@pytest.mark.parametrize(
    "change, reason",
    [
        pytest.param({"dirty": True}, "has local changes", id="dirty-tree"),
        pytest.param(
            {"active": ["multi-user.target", "graphical.target"]},
            "the player is not running",
            id="desktop-running",
        ),
        pytest.param(
            {"tracking": None},
            "no branch to pull from: fatal: HEAD does not point to a branch",
            id="no-upstream",
        ),
        pytest.param(
            {"broken": ["git rev-parse"]},
            "no branch to pull from: error: rev-parse failed",
            id="git-fails-otherwise",
        ),
    ],
)
def test_update_refuses_in_one_line_and_pulls_nothing(pi, change, reason):
    pi.state |= {"upstream": NEW_HEAD} | change

    run = pi.zm("update")

    assert run.code != 0
    assert run.err.splitlines() == [run.err.strip()]
    assert reason in run.err
    assert pi.state["head"] == OLD_HEAD
    assert not any(changes_something(call) for call in run.calls)


def test_rollback_returns_to_the_commit_and_venv_before_without_pip(pi):
    pi.state["upstream"] = NEW_HEAD
    before = pi.current_venv()
    assert pi.zm("update").code == 0

    run = pi.zm("rollback")

    assert run.code == 0, run.err
    assert pi.state["head"] == OLD_HEAD
    assert pi.current_venv() == before
    assert not [call for call in run.calls if "pip" in call]
    steps = [
        first(run.calls, "git", "-C", str(pi.repo), "reset", "--keep"),
        first(run.calls, "systemctl", "stop", *SERVICES),
        first(run.calls, "mv", "-T"),
        first(run.calls, "systemctl", "start"),
    ]
    assert steps == sorted(steps)


def test_rollback_leaves_config_txt_as_install_wrote_it(pi):
    installed = pi.config_txt.read_bytes()
    pi.state["upstream"] = NEW_HEAD
    assert pi.zm("update").code == 0

    assert pi.zm("rollback").code == 0

    assert pi.config_txt.read_bytes() == installed


@pytest.mark.parametrize(
    "previous, head, reason",
    [
        pytest.param(
            f"{OLD_HEAD} {NEW_HEAD} VENV",
            "c" * 40,
            "would drop the commits since",
            id="head-moved-since-the-update",
        ),
        # An update OLD -> NEW that went back by itself, or a rollback.
        pytest.param(
            f"{OLD_HEAD} {NEW_HEAD} VENV",
            OLD_HEAD,
            f"already back at {OLD_HEAD}, the commit before the last zm"
            " update; nothing to roll back",
            id="already-back",
        ),
        pytest.param(
            OLD_HEAD,
            NEW_HEAD,
            "no rollback recorded by this zm version; run ./zm update first",
            id="written-by-an-older-zm",
        ),
    ],
)
def test_rollback_refuses_in_one_line_changing_nothing(
    pi, previous, head, reason
):
    venv = pi.current_venv()
    pi.previous.write_text(previous.replace("VENV", str(venv)) + "\n")
    pi.state["head"] = head

    run = pi.zm("rollback")

    assert run.code != 0
    assert run.err.splitlines() == [run.err.strip()]
    assert reason in run.err
    assert pi.state["head"] == head
    assert pi.current_venv() == venv
    assert not any(changes_something(call) for call in run.calls)


@pytest.mark.parametrize(
    "command, changed, note",
    [
        pytest.param("update", ["src/zeitmaschine/app.py"], None, id="code"),
        pytest.param(
            "update",
            ["deploy/zeitmaschine-player.service"],
            "run ./zm install again\n",
            id="unit",
        ),
        pytest.param(
            "update",
            ["deploy/config-txt.block"],
            "run ./zm install again, then sudo reboot",
            id="config-txt-block",
        ),
        pytest.param("update", ["zm"], "run ./zm install again\n", id="zm"),
        pytest.param(
            "rollback",
            ["deploy/zeitmaschine-player.service"],
            "run ./zm install again\n",
            id="rollback",
        ),
    ],
)
def test_a_changed_deploy_folder_or_zm_asks_for_zm_install(
    pi, command, changed, note
):
    pi.state["upstream"] = NEW_HEAD
    if command == "rollback":
        assert pi.zm("update").code == 0
    pi.state["changed"] = changed

    run = pi.zm(command)

    assert run.code == 0, run.err
    if note is None:
        assert "zm install" not in run.out
    else:
        assert note in run.out


@pytest.mark.parametrize(
    "now, mode, target",
    [
        pytest.param("zeitmaschine.target", "desktop", "graphical.target"),
        pytest.param("graphical.target", "festival", "zeitmaschine.target"),
    ],
)
def test_e7_zm_mode_switches_the_boot_target_and_now(pi, now, mode, target):
    pi.state |= {"default": now, "active": ["multi-user.target", now]}

    run = pi.zm("mode", mode)

    assert run.code == 0, run.err
    assert ["sudo", "systemctl", "set-default", target] in run.calls
    assert ["sudo", "systemctl", "isolate", target] in run.calls
    assert pi.state["default"] == target
    assert target in pi.state["active"]


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(("update",), id="update"),
        pytest.param(("rollback",), id="rollback"),
        pytest.param(("status",), id="status"),
        pytest.param(("logs",), id="logs"),
        pytest.param(("mode", "desktop"), id="mode"),
        pytest.param(("bench",), id="bench"),
        pytest.param(("scene", "new", "Live"), id="scene"),
        pytest.param(("migrate",), id="migrate"),
        pytest.param(("import-legacy", "/media/stick"), id="import-legacy"),
    ],
)
def test_dry_run_changes_nothing(pi, args):
    pi.state["upstream"] = NEW_HEAD
    # A rollback to NEW_HEAD, as if the update before had reached OLD_HEAD.
    pi.previous.write_text(f"{NEW_HEAD} {OLD_HEAD} {pi.current_venv()}\n")
    before = pi.files()

    run = pi.zm(*args, "--dry-run")

    assert run.code == 0, run.err
    assert pi.files() == before
    assert not any(changes_something(call) for call in run.calls)
    assert pi.state["head"] == OLD_HEAD


def test_dry_run_of_install_lists_the_checks_and_changes_nothing(new_pi):
    before = new_pi.files()

    run = new_pi.zm("install", "--dry-run")

    assert run.code == 0, run.err
    assert "preflight ok: Debian GNU/Linux 13 (trixie)" in run.out
    assert "+ sudo apt-get install -y python3-venv python3-evdev" in run.out
    for line in OLD_LINES:
        assert f"zm: config.txt: disabling {line}" in run.out
    assert new_pi.files() == before
    assert not any(changes_something(call) for call in run.calls)


def test_dry_run_of_update_lists_the_venv_a_changed_lock_needs(pi):
    pi.state["upstream"] = NEW_HEAD

    run = pi.zm("update", "--dry-run")

    assert run.code == 0, run.err
    assert " -m pip install --require-hashes -r " in run.out


def test_status_prints_origin_branch_and_upstream(pi):

    run = pi.zm("status")

    assert run.code == 0, run.err
    assert f"origin:  {ORIGIN}, branch main, upstream origin/main" in run.out
