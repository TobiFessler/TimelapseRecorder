"""System page: what runs where, and the power actions (step 5.7)."""

import logging
import socket
import subprocess

import pytest
from fastapi.testclient import TestClient
from web_helpers import OWN_PAGE, web

from zeitmaschine.core.config import Config
from zeitmaschine.core.scenes.format import write_data_version
from zeitmaschine.pi.network import (
    Fallback,
    NetworkMode,
    NetworkState,
    local_name,
)
from zeitmaschine.web import system as system_module
from zeitmaschine.web.app import create_app
from zeitmaschine.web.system import FakeSystem, LinuxSystem


def test_system_names_version_host_and_addresses(tmp_path):
    system = FakeSystem(address_list=["192.168.1.20", "fd00::20"])

    with web(tmp_path, system=system) as client:
        response = client.get("/api/system")

    body = response.json()
    buttons = body.pop("buttons")
    assert body == {
        "version": "0.1.0 (abc1234)",
        "host_name": socket.gethostname(),
        "local_name": local_name(socket.gethostname()),
        "addresses": ["192.168.1.20", "fd00::20"],
        "config_txt": "missing",
        "wlan": {"mode": "unknown", "ssid": None, "automatic": None},
        "throttled": {
            "under_voltage": False,
            "freq_capped": False,
            "throttled": False,
            "soft_temp_limit": False,
            "under_voltage_occurred": False,
            "freq_capped_occurred": False,
            "throttled_occurred": False,
            "soft_temp_limit_occurred": False,
        },
    }
    assert len(buttons) == 5


def test_system_names_under_voltage_and_throttling(tmp_path):
    # The test Pi on its weak supply.
    system = FakeSystem(throttled_bits=0x50005)

    with web(tmp_path, system=system) as client:
        flags = client.get("/api/system").json()["throttled"]

    assert {name for name, on in flags.items() if on} == {
        "under_voltage",
        "throttled",
        "under_voltage_occurred",
        "throttled_occurred",
    }


def test_system_off_a_pi_has_no_throttled_flags(tmp_path):
    with web(tmp_path, system=FakeSystem(throttled_bits=None)) as client:
        response = client.get("/api/system")

    assert response.status_code == 200
    assert response.json()["throttled"] is None


def test_the_web_service_reads_the_flags_as_the_player_does(monkeypatch):
    monkeypatch.setattr(system_module, "read_throttled", lambda: 0x50000)

    assert LinuxSystem().throttled() == 0x50000


@pytest.mark.parametrize(
    "state, wlan",
    [
        pytest.param(
            NetworkState(NetworkMode.CLIENT, "Atelier", "192.168.1.20"),
            {"mode": "client", "ssid": "Atelier", "automatic": None},
            id="client",
        ),
        pytest.param(
            NetworkState(
                NetworkMode.HOTSPOT, "Zeitmaschine", "10.42.0.1", "geheim"
            ),
            {"mode": "hotspot", "ssid": "Zeitmaschine", "automatic": None},
            id="hotspot",
        ),
        pytest.param(
            NetworkState(
                NetworkMode.HOTSPOT,
                "Zeitmaschine",
                "10.42.0.1",
                fallback=Fallback.NO_NETWORK,
            ),
            {
                "mode": "hotspot",
                "ssid": "Zeitmaschine",
                "automatic": "no_network",
            },
            id="automatic-no-network",
        ),
        pytest.param(
            NetworkState(
                NetworkMode.HOTSPOT,
                "Zeitmaschine",
                "10.42.0.1",
                fallback=Fallback.NOT_CONNECTED,
            ),
            {
                "mode": "hotspot",
                "ssid": "Zeitmaschine",
                "automatic": "not_connected",
            },
            id="automatic-not-connected",
        ),
    ],
)
def test_e8_system_names_the_wlan_mode_never_the_password(
    tmp_path, state, wlan
):
    with web(tmp_path, system=FakeSystem(wlan_state=state)) as client:
        response = client.get("/api/system")

    assert response.json()["wlan"] == wlan
    assert "geheim" not in response.text


def test_e8_the_web_service_never_reads_the_hotspot_password(monkeypatch):
    asked = []
    monkeypatch.setattr(
        system_module,
        "read_state",
        lambda **kwargs: asked.append(kwargs) or NetworkState(),
    )

    assert LinuxSystem().wlan() == NetworkState()
    assert asked == [{"password": False}]


def test_system_names_the_local_name_first_label_lower_case(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(socket, "gethostname", lambda: "Zeitmaschine.fritz.box")

    with web(tmp_path) as client:
        body = client.get("/api/system").json()

    assert body["host_name"] == "Zeitmaschine.fritz.box"
    assert body["local_name"] == "zeitmaschine.local"


def test_5_7c_system_names_the_button_pins_from_config_txt(tmp_path):
    config_txt = tmp_path / "config.txt"
    config_txt.write_text(
        "[all]\ndtoverlay=gpio-key,gpio=18,keycode=18,label=e\n",
        encoding="utf-8",
    )

    with web(tmp_path, boot_config=config_txt) as client:
        buttons = client.get("/api/system").json()["buttons"]

    assert buttons[-1] == {
        "button": "next",
        "symbol": "▶|",
        "name": "Nächste",
        "gpio": 18,
        "keycode": 18,
        "in_config": True,
    }
    assert [b["in_config"] for b in buttons] == [False] * 4 + [True]


def test_5_7c_system_falls_back_without_config_txt(tmp_path):
    with web(tmp_path, boot_config=tmp_path / "missing.txt") as client:
        buttons = client.get("/api/system").json()["buttons"]

    assert [(b["symbol"], b["gpio"], b["in_config"]) for b in buttons] == [
        ("◀◀", 2, False),
        ("▶/❚❚", 3, False),
        ("▶▶", 4, False),
        ("|◀", 17, False),
        ("▶|", 27, False),
    ]


def test_5_7c_system_tells_an_unreadable_config_txt_from_a_missing_one(
    tmp_path,
):
    # A directory: unreadable even for root, as tests may run on CI.
    with web(tmp_path, boot_config=tmp_path) as client:
        body = client.get("/api/system").json()

    assert body["config_txt"] == "unreadable"
    assert [b["in_config"] for b in body["buttons"]] == [False] * 5


@pytest.mark.parametrize("action", ["shutdown", "reboot"])
def test_power_action_runs_once_after_the_response(tmp_path, action):
    write_data_version(tmp_path)
    system = FakeSystem()
    app = create_app(
        Config(tmp_path),
        system,
        static_dir=tmp_path / "none",
        boot_config=tmp_path / "none",
    )

    async def note_response_sent(scope, receive, send):
        async def spy(message):
            await send(message)
            if message["type"] == "http.response.body" and not message.get(
                "more_body"
            ):
                system.actions.append("response sent")

        await app(scope, receive, spy)

    with TestClient(note_response_sent, **OWN_PAGE) as client:
        response = client.post(f"/api/system/{action}")

    assert response.status_code == 202
    assert system.actions == ["response sent", action]


def test_addresses_leave_out_link_local(monkeypatch):
    monkeypatch.setattr(
        system_module,
        "_run",
        lambda _: "192.168.1.20 169.254.7.1 fd00::20 fe80::1",
    )

    assert LinuxSystem().addresses() == ["192.168.1.20", "fd00::20"]


@pytest.fixture(name="systemctl")
def fixture_systemctl(monkeypatch):
    """subprocess.run on Linux records the commands; set result to fail
    them."""

    class Fake:  # pylint: disable=too-few-public-methods
        """The commands run with their timeout, and what the next does."""

        def __init__(self):
            self.commands = []
            self.result = subprocess.CompletedProcess([], 0, "", "")

        def run(self, command, **kwargs):
            """subprocess.run: returns result, or raises it, or with
            check=True raises CalledProcessError for a failed result."""
            self.commands.append((command, kwargs.get("timeout")))
            if isinstance(self.result, Exception):
                raise self.result
            if kwargs.get("check") and self.result.returncode:
                raise subprocess.CalledProcessError(
                    self.result.returncode,
                    command,
                    self.result.stdout,
                    self.result.stderr,
                )
            return self.result

    fake = Fake()
    monkeypatch.setattr(system_module.sys, "platform", "linux")
    monkeypatch.setattr(system_module.subprocess, "run", fake.run)
    return fake


@pytest.mark.parametrize(
    "method, action", [("shutdown", "poweroff"), ("reboot", "reboot")]
)
def test_power_action_runs_systemctl_without_a_password_and_a_timeout(
    systemctl, method, action
):
    getattr(LinuxSystem(), method)()

    [(command, timeout)] = systemctl.commands
    assert command == ["systemctl", "--no-ask-password", action]
    assert timeout is not None and timeout > 0


@pytest.mark.parametrize(
    "result, logged",
    [
        pytest.param(
            subprocess.CompletedProcess([], 1, "", "Access denied"),
            "exit code 1: Access denied",
            id="refused",
        ),
        pytest.param(
            FileNotFoundError(2, "No such file", "systemctl"),
            "No such file",
            id="no-systemctl",
        ),
        pytest.param(
            subprocess.TimeoutExpired("systemctl", 30),
            "timed out",
            id="hangs",
        ),
    ],
)
def test_a_failed_power_action_is_one_log_line_not_a_traceback(
    systemctl, caplog, result, logged
):
    systemctl.result = result

    with caplog.at_level(logging.ERROR, logger="zeitmaschine.web.system"):
        LinuxSystem().reboot()

    [record] = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert logged in record.getMessage()
    assert record.exc_info is None


def test_a_power_action_killed_by_the_shutdown_logs_no_error(systemctl, caplog):
    """poweroff and reboot may kill systemctl itself: that is success."""
    systemctl.result = subprocess.CompletedProcess([], -15, "", "")

    with caplog.at_level(logging.INFO, logger="zeitmaschine.web.system"):
        LinuxSystem().shutdown()

    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert any(
        "ended by signal 15" in r.getMessage()
        for r in caplog.records
        if r.levelno == logging.INFO
    )
