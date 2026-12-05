"""The player's side of the WLAN (step 5.4): E8 through nmcli and units."""

import logging
import subprocess

import pytest

from zeitmaschine.pi import network, system
from zeitmaschine.pi.network import (
    HOTSPOT_UUID,
    Fallback,
    NetworkMode,
    NetworkState,
)

CLIENT_UUID = "0b3e5d1c-1111-4222-8333-944455556666"
PASSWORD = "abcd-efgh-2345"


def done(stdout="", code=0, stderr=""):
    """What subprocess.run returns."""
    return subprocess.CompletedProcess([], code, stdout, stderr)


# Recorded from nmcli -t -f GENERAL.CON-UUID,IP4.ADDRESS device show wlan0
# and nmcli -e no -g 802-11-wireless.ssid connection show uuid UUID.
HOTSPOT = {
    "device": done(
        f"GENERAL.CON-UUID:{HOTSPOT_UUID}\nIP4.ADDRESS[1]:10.42.0.1/24\n"
    ),
    "ssid": done("Zeitmaschine\n"),
}
CLIENT = {
    "device": done(
        f"GENERAL.CON-UUID:{CLIENT_UUID}\nIP4.ADDRESS[1]:192.168.1.20/24\n"
    ),
    "ssid": done("Atelier: 2. Stock\n"),
}
DISCONNECTED = {"device": done("GENERAL.CON-UUID:\n")}


@pytest.fixture(name="pi")
def fixture_pi(monkeypatch, tmp_path):
    """subprocess.run answers nmcli as in nmcli and records systemctl;
    the password file is in tmp_path, the fallback file there too, but
    missing."""

    class Fake:  # pylint: disable=too-few-public-methods
        """nmcli's answers, by "device" and "ssid"; the systemctl run."""

        def __init__(self):
            self.nmcli = CLIENT
            self.systemctl = done()
            self.started = []
            self.nmcli_runs = 0

        def run(self, command, **_):
            """subprocess.run: an answer, or raised."""
            if command[0] == "systemctl":
                self.started.append(command)
                answer = self.systemctl
            else:
                self.nmcli_runs += 1
                answer = self.nmcli["device" if "device" in command else "ssid"]
            if isinstance(answer, Exception):
                raise answer
            return answer

    password = tmp_path / "wlan-password"
    password.write_text(PASSWORD + "\n")
    monkeypatch.setattr(network, "PASSWORD_FILE", password)
    monkeypatch.setattr(network, "FALLBACK_FILE", tmp_path / "wlan-auto")
    fake = Fake()
    monkeypatch.setattr(subprocess, "run", fake.run)
    return fake


@pytest.mark.parametrize(
    "answers, state",
    [
        pytest.param(
            HOTSPOT,
            NetworkState(
                NetworkMode.HOTSPOT, "Zeitmaschine", "10.42.0.1", PASSWORD
            ),
            id="hotspot",
        ),
        pytest.param(
            CLIENT,
            NetworkState(
                NetworkMode.CLIENT, "Atelier: 2. Stock", "192.168.1.20"
            ),
            id="client-connected",
        ),
        pytest.param(
            DISCONNECTED, NetworkState(NetworkMode.CLIENT), id="disconnected"
        ),
        pytest.param(
            {"device": FileNotFoundError(2, "No such file", "nmcli")},
            NetworkState(),
            id="no-nmcli",
        ),
        pytest.param(
            {"device": subprocess.TimeoutExpired("nmcli", 2)},
            NetworkState(),
            id="nmcli-hangs",
        ),
        pytest.param(
            {"device": done(code=8, stderr="NetworkManager is not running")},
            NetworkState(),
            id="no-network-manager",
        ),
        pytest.param(
            {"device": done(code=10, stderr="Device 'wlan0' not found")},
            NetworkState(),
            id="no-wlan0",
        ),
        pytest.param(
            {"device": done("Error: \x00\x7f garbage\n")},
            NetworkState(),
            id="garbage",
        ),
        pytest.param(
            HOTSPOT | {"ssid": subprocess.TimeoutExpired("nmcli", 2)},
            NetworkState(),
            id="ssid-hangs",
        ),
    ],
)
def test_e8_network_state_from_nmcli(pi, answers, state):
    pi.nmcli = answers

    assert system.linux_actions().network_state() == state


def test_e8_hotspot_without_a_readable_password_shows_none(pi):
    pi.nmcli = HOTSPOT
    network.PASSWORD_FILE.chmod(0)

    assert network.read_state().password is None


@pytest.mark.parametrize(
    "answers, text, fallback",
    [
        pytest.param(
            HOTSPOT, "no-network\n", Fallback.NO_NETWORK, id="no-network"
        ),
        pytest.param(
            HOTSPOT,
            "not-connected\n",
            Fallback.NOT_CONNECTED,
            id="not-connected",
        ),
        pytest.param(HOTSPOT, None, None, id="by-hand"),
        pytest.param(HOTSPOT, "bogus\n", None, id="unknown-reason"),
        # Only a hotspot came up by itself; never a client network.
        pytest.param(CLIENT, "no-network\n", None, id="client"),
    ],
)
def test_e8_network_state_says_why_the_hotspot_came_up_by_itself(
    pi, answers, text, fallback
):
    pi.nmcli = answers
    if text is not None:
        network.FALLBACK_FILE.write_text(text, encoding="utf-8")

    assert network.read_state().fallback is fallback


def test_e8_an_unreadable_fallback_file_is_no_fallback(pi):
    pi.nmcli = HOTSPOT
    network.FALLBACK_FILE.write_text("no-network\n", encoding="utf-8")
    network.FALLBACK_FILE.chmod(0)

    assert network.read_state().fallback is None


def test_e8_network_state_without_the_password_when_asked(pi):
    pi.nmcli = HOTSPOT

    state = network.read_state(password=False)

    assert state == NetworkState(
        NetworkMode.HOTSPOT, "Zeitmaschine", "10.42.0.1"
    )


def test_e8_the_log_says_when_the_hotspot_came_up_by_itself(pi, caplog):
    pi.nmcli = HOTSPOT
    network.FALLBACK_FILE.write_text("not-connected\n", encoding="utf-8")

    with caplog.at_level(logging.INFO):
        system.linux_actions().network_state()

    assert (
        "WLAN: Hotspot, Zeitmaschine, 10.42.0.1,"
        " automatisch: WLAN nicht erreichbar"
    ) in caplog.text


def test_e8_network_state_reads_nmcli_at_most_every_cache_s(pi, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(network.time, "monotonic", lambda: now[0])
    actions = system.linux_actions()
    actions.network_state()
    reads = pi.nmcli_runs

    now[0] += network.CACHE_S - 0.1
    actions.network_state()
    assert pi.nmcli_runs == reads
    now[0] += 0.1
    actions.network_state()
    assert pi.nmcli_runs == 2 * reads


def test_e8_a_failed_read_keeps_the_last_known_state_for_a_while(
    pi, monkeypatch
):
    """A busy Pi: nmcli times out once; the hotspot entry stays put."""
    now = [100.0]
    monkeypatch.setattr(network.time, "monotonic", lambda: now[0])
    actions = system.linux_actions()
    pi.nmcli = HOTSPOT
    assert actions.network_state().mode is NetworkMode.HOTSPOT

    pi.nmcli = {"device": subprocess.TimeoutExpired("nmcli", 2)}
    now[0] += network.CACHE_S
    assert actions.network_state().mode is NetworkMode.HOTSPOT
    now[0] += network.CACHE_S
    assert actions.network_state().mode is NetworkMode.HOTSPOT
    now[0] += network.CACHE_S
    assert actions.network_state().mode is NetworkMode.UNKNOWN


def test_e8_a_failed_read_right_after_a_switch_says_unknown(pi, monkeypatch):
    monkeypatch.setattr(network.time, "monotonic", lambda: 100.0)
    actions = system.linux_actions()
    assert actions.network_state().mode is NetworkMode.CLIENT

    actions.set_hotspot(True)
    pi.nmcli = {"device": subprocess.TimeoutExpired("nmcli", 2)}

    assert actions.network_state().mode is NetworkMode.UNKNOWN


def test_e8_a_switch_shows_its_outcome_at_the_next_read(pi, monkeypatch):
    monkeypatch.setattr(network.time, "monotonic", lambda: 100.0)
    actions = system.linux_actions()
    assert actions.network_state().mode is NetworkMode.CLIENT

    actions.set_hotspot(True)
    pi.nmcli = HOTSPOT

    assert actions.network_state().mode is NetworkMode.HOTSPOT


def test_e8_after_a_switch_every_read_asks_nmcli_until_it_settled(
    pi, monkeypatch
):
    """NetworkManager joins and gets an address some seconds later."""
    now = [100.0]
    monkeypatch.setattr(network.time, "monotonic", lambda: now[0])
    actions = system.linux_actions()
    actions.set_hotspot(True)
    actions.network_state()
    reads = pi.nmcli_runs

    now[0] += 2.0
    actions.network_state()
    assert pi.nmcli_runs > reads
    now[0] = 100.0 + network.SETTLING_S
    actions.network_state()
    reads = pi.nmcli_runs
    now[0] += 2.0
    actions.network_state()
    assert pi.nmcli_runs == reads


@pytest.mark.parametrize(
    "answers, action, unit",
    [
        pytest.param(
            HOTSPOT,
            ("set_hotspot", False),
            "zeitmaschine-wlan@client.service",
            id="hotspot-off",
        ),
        pytest.param(
            CLIENT,
            ("set_hotspot", True),
            "zeitmaschine-wlan@hotspot.service",
            id="hotspot-on",
        ),
        pytest.param(
            DISCONNECTED,
            ("set_hotspot", True),
            "zeitmaschine-wlan@hotspot.service",
            id="hotspot-on-unconnected",
        ),
        pytest.param(
            {"device": done(code=8)},
            ("set_hotspot", True),
            "zeitmaschine-wlan@hotspot.service",
            id="hotspot-on-mode-unknown",
        ),
        pytest.param(
            HOTSPOT,
            ("new_wlan_password",),
            "zeitmaschine-wlan@new-password.service",
            id="new-password",
        ),
    ],
)
def test_e8_a_wlan_action_starts_its_unit_without_a_password_prompt(
    pi, answers, action, unit
):
    pi.nmcli = answers
    name, *args = action

    assert getattr(system.linux_actions(), name)(*args) is True

    assert pi.started == [["systemctl", "--no-ask-password", "start", unit]]


@pytest.mark.parametrize(
    "answers, systemctl, action, started",
    [
        pytest.param(
            CLIENT,
            done(code=1, stderr="Job failed"),
            ("set_hotspot", True),
            1,
            id="hotspot-on-refused",
        ),
        pytest.param(
            CLIENT,
            subprocess.TimeoutExpired("systemctl", 30),
            ("new_wlan_password",),
            1,
            id="new-password-hangs",
        ),
    ],
)
def test_e8_a_failed_wlan_action_returns_false(
    pi, answers, systemctl, action, started
):
    pi.nmcli = answers
    pi.systemctl = systemctl
    name, *args = action

    assert getattr(system.linux_actions(), name)(*args) is False

    assert len(pi.started) == started


def test_update_queues_its_unit_without_waiting_or_a_password_prompt(pi):
    """zm update stops the player on its way: the player only queues it."""
    assert system.linux_actions().start_update() is True

    assert pi.started == [
        [
            "systemctl",
            "--no-ask-password",
            "start",
            "--no-block",
            "zeitmaschine-update.service",
        ]
    ]


@pytest.mark.parametrize(
    "state, running",
    [
        ("activating", True),  # a oneshot unit while it runs
        ("inactive", False),
        ("failed", False),
    ],
)
def test_update_running_asks_systemd_for_the_units_state(pi, state, running):
    pi.systemctl = done(stdout=state + "\n")

    assert system.linux_actions().update_running() is running

    assert pi.started == [
        [
            "systemctl",
            "show",
            "-p",
            "ActiveState",
            "--value",
            "zeitmaschine-update.service",
        ]
    ]


def test_an_update_systemd_refuses_returns_false(pi):
    pi.systemctl = done(code=5, stderr="Unit not found")

    assert system.linux_actions().start_update() is False


def test_e8_the_hotspot_password_is_never_logged(pi, caplog):
    pi.nmcli = HOTSPOT
    actions = system.linux_actions()

    with caplog.at_level(logging.DEBUG):
        assert actions.network_state().password == PASSWORD
        actions.set_hotspot(False)
        actions.new_wlan_password()
        actions.network_state()

    assert "WLAN: Hotspot, Zeitmaschine, 10.42.0.1" in caplog.text
    assert PASSWORD not in caplog.text


@pytest.mark.parametrize(
    ("host_name", "name"),
    [
        pytest.param("zeitmaschine", "zeitmaschine.local", id="plain"),
        pytest.param("Zeitmaschine-2", "zeitmaschine-2.local", id="case"),
        pytest.param("zeitmaschine.local", "zeitmaschine.local", id="local"),
        pytest.param("zm.fritz.box", "zm.local", id="fqdn"),
        pytest.param("localhost", None, id="localhost"),
        pytest.param("", None, id="empty"),
    ],
)
def test_e8_the_local_name_is_the_host_names_first_label(host_name, name):
    assert network.local_name(host_name) == name


def test_e8_the_local_name_reads_the_host_name(monkeypatch):
    monkeypatch.setattr(network.socket, "gethostname", lambda: "zm-pi4")

    assert network.local_name() == "zm-pi4.local"
