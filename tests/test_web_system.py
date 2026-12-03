"""System page: what runs where, and the power actions (step 5.7)."""

import logging
import socket
import subprocess

import pytest
from fastapi.testclient import TestClient
from web_helpers import OWN_PAGE, web

from zeitmaschine.config import Config
from zeitmaschine.scenes import write_data_version
from zeitmaschine.web import system as system_module
from zeitmaschine.web.app import create_app
from zeitmaschine.web.system import FakeSystem, LinuxSystem


def test_system_names_version_host_and_addresses(tmp_path):
    system = FakeSystem(address_list=["192.168.1.20", "fd00::20"])

    with web(tmp_path, system=system) as client:
        response = client.get("/api/system")

    assert response.json() == {
        "version": "0.1.0 (abc1234)",
        "host_name": socket.gethostname(),
        "addresses": ["192.168.1.20", "fd00::20"],
    }


@pytest.mark.parametrize("action", ["shutdown", "reboot"])
def test_power_action_runs_once_after_the_response(tmp_path, action):
    write_data_version(tmp_path)
    system = FakeSystem()
    app = create_app(Config(tmp_path), system, static_dir=tmp_path / "none")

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
