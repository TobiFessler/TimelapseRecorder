"""The machine the web service runs on: probes, power actions, `/api/system`.

Probes give None when they cannot read their value (another OS, no
vcgencmd), never an error. Tests use FakeSystem, so they never run
systemctl.
"""

import asyncio
import dataclasses
import ipaddress
import logging
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from functools import cache
from importlib import metadata
from pathlib import Path
from typing import Literal, Protocol

from fastapi import APIRouter, BackgroundTasks, Request
from pydantic import BaseModel, Field

from zeitmaschine.pi.network import (
    Fallback,
    NetworkMode,
    NetworkState,
    local_name,
    read_state,
)
from zeitmaschine.pi.power import Throttled as ThrottledBits
from zeitmaschine.pi.power import read_throttled
from zeitmaschine.web.buttons import ButtonPin, ConfigTxtState, read_buttons

logger = logging.getLogger(__name__)

_THERMAL_ZONE = Path("/sys/class/thermal/thermal_zone0/temp")
_UPTIME = Path("/proc/uptime")
_REPO = Path(__file__).resolve().parents[3]
_COMMAND_TIMEOUT_S = 5.0
# As the player's system._TIMEOUT_S: systemd only queues the job.
_POWER_TIMEOUT_S = 30.0


class System(Protocol):
    """Health probes and power actions; the probes block, call off the loop."""

    def cpu_temperature_c(self) -> float | None:
        """CPU temperature in °C."""

    def throttled(self) -> int | None:
        """The bit field of `vcgencmd get_throttled`."""

    def uptime_s(self) -> float | None:
        """Seconds since boot."""

    def version(self) -> str:
        """Package version, with the git commit when known."""

    def addresses(self) -> list[str]:
        """IPv4 and IPv6 addresses, without loopback and link-local."""

    def wlan(self) -> NetworkState:
        """The WLAN mode and network (E8), without the hotspot password."""

    def shutdown(self) -> None:
        """Power the machine off."""

    def reboot(self) -> None:
        """Restart the machine."""


class LinuxSystem:
    """The Raspberry Pi; on another OS the probes give None and the power
    actions only log."""

    def cpu_temperature_c(self) -> float | None:
        """From the kernel's first thermal zone, in millidegrees."""
        try:
            millidegrees = _THERMAL_ZONE.read_text(encoding="ascii")
            return int(millidegrees) / 1000
        except (OSError, ValueError):
            return None

    def throttled(self) -> int | None:
        """From the Pi firmware, as the player reads it; None where
        vcgencmd is missing or its answer unreadable."""
        return read_throttled()

    def uptime_s(self) -> float | None:
        """The first number in /proc/uptime."""
        try:
            return float(_UPTIME.read_text(encoding="ascii").split()[0])
        except (OSError, ValueError, IndexError):
            return None

    def version(self) -> str:
        """Read once, it does not change while the service runs."""
        return _version()

    def addresses(self) -> list[str]:
        """From `hostname -I` (Debian's, which leaves out loopback and
        IPv6 link-local); none where it is missing, as on macOS."""
        # The standard library cannot list interface addresses portably,
        # and asking the resolver for the host name gives 127.0.1.1 on
        # Raspberry Pi OS.
        output = _run(["hostname", "-I"])
        # IPv4 link-local (169.254.x.x) appears on a cable without DHCP;
        # a phone on the WLAN cannot open it.
        return [
            address
            for address in (output or "").split()
            if not ipaddress.ip_address(address).is_link_local
        ]

    def wlan(self) -> NetworkState:
        """From nmcli, as the player reads it; UNKNOWN where it fails."""
        return read_state(password=False)

    def shutdown(self) -> None:
        """systemctl poweroff; the polkit rule of step 5.8 allows it."""
        _power("poweroff")

    def reboot(self) -> None:
        """systemctl reboot."""
        _power("reboot")


@dataclass
class FakeSystem:
    """A system for tests: fixed probe values, power actions recorded."""

    temperature_c: float | None = 48.5
    throttled_bits: int | None = 0
    uptime: float | None = 3600.0
    version_text: str = "0.1.0 (abc1234)"
    address_list: list[str] = field(
        default_factory=lambda: ["192.168.1.20", "fd00::20"]
    )
    wlan_state: NetworkState = field(default_factory=NetworkState)
    actions: list[str] = field(default_factory=list)

    def cpu_temperature_c(self) -> float | None:
        """temperature_c."""
        return self.temperature_c

    def throttled(self) -> int | None:
        """throttled_bits."""
        return self.throttled_bits

    def uptime_s(self) -> float | None:
        """uptime."""
        return self.uptime

    def version(self) -> str:
        """version_text."""
        return self.version_text

    def addresses(self) -> list[str]:
        """address_list."""
        return self.address_list

    def wlan(self) -> NetworkState:
        """wlan_state."""
        return self.wlan_state

    def shutdown(self) -> None:
        """Recorded in actions."""
        self.actions.append("shutdown")

    def reboot(self) -> None:
        """Recorded in actions."""
        self.actions.append("reboot")


def _run(command: list[str]) -> str | None:
    """A command's stripped output; None if it fails or is missing."""
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=_COMMAND_TIMEOUT_S,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip()


@cache
def _version() -> str:
    # The Pi runs from a git checkout (`zm update` pulls), so the commit
    # tells which code runs; the package version alone does not change.
    try:
        version = metadata.version("zeitmaschine")
    except metadata.PackageNotFoundError:
        version = "unbekannt"
    commit = _run(["git", "-C", str(_REPO), "rev-parse", "--short", "HEAD"])
    return f"{version} ({commit})" if commit else version


def _power(action: str) -> None:
    """systemctl ACTION as the player's system._systemctl runs it, which
    the web cannot import (it loads the player's app). A refusal or a hang
    is one log line: it runs after the 202, so nobody else hears of it."""
    if not sys.platform.startswith("linux"):
        logger.info("would run systemctl %s (not on Linux)", action)
        return
    # Never wait for a password nobody is there to type.
    command = ["systemctl", "--no-ask-password", action]
    logger.warning("%s", " ".join(command))
    try:
        subprocess.run(
            command,
            timeout=_POWER_TIMEOUT_S,
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as error:
        if error.returncode < 0:
            # The shutdown it asked for killed it: no failure.
            logger.info(
                "%s: ended by signal %d",
                " ".join(command),
                -error.returncode,
            )
            return
        logger.error(
            "%s: exit code %d: %s",
            " ".join(command),
            error.returncode,
            error.stderr.strip(),
        )
    except (OSError, subprocess.SubprocessError) as error:
        logger.error("%s: %s", " ".join(command), error)


_MODES: dict[NetworkMode, Literal["hotspot", "client", "unknown"]] = {
    NetworkMode.HOTSPOT: "hotspot",
    NetworkMode.CLIENT: "client",
    NetworkMode.UNKNOWN: "unknown",
}
_FALLBACKS: dict[Fallback, Literal["no_network", "not_connected"]] = {
    Fallback.NO_NETWORK: "no_network",
    Fallback.NOT_CONNECTED: "not_connected",
}


class WlanInfo(BaseModel):
    """The WLAN mode now (E8); the hotspot password only the service mode
    shows."""

    mode: Literal["hotspot", "client", "unknown"] = Field(
        description="unknown when NetworkManager cannot be asked"
    )
    ssid: str | None = Field(
        description="The hotspot's name or the network joined; null for" " none"
    )
    automatic: Literal["no_network", "not_connected"] | None = Field(
        description="Set while a hotspot runs that came up by itself at"
        " boot, the stored mode being client: no known network in range"
        " (no_network), or one in range but not joined within 60 s"
        " (not_connected). For this boot only; null otherwise"
    )

    @classmethod
    def of(cls, state: NetworkState) -> "WlanInfo":
        """The API's view of read_state()."""
        return cls(
            mode=_MODES[state.mode],
            ssid=state.ssid,
            automatic=_FALLBACKS[state.fallback] if state.fallback else None,
        )


class Throttled(BaseModel):
    """The Pi's `vcgencmd get_throttled` flags: now, and since boot."""

    under_voltage: bool
    freq_capped: bool
    throttled: bool
    soft_temp_limit: bool
    under_voltage_occurred: bool
    freq_capped_occurred: bool
    throttled_occurred: bool
    soft_temp_limit_occurred: bool

    @classmethod
    def of(cls, bits: int | None) -> "Throttled | None":
        """The API's view of the bit field; None for None."""
        if bits is None:
            return None
        return cls(**dataclasses.asdict(ThrottledBits.of(bits)))


class SystemInfo(BaseModel):
    """How to find the machine on the network, what runs on it, and how
    its buttons are wired."""

    version: str = Field(description="Package version and git commit")
    host_name: str
    local_name: str | None = Field(
        description="The name to open the interface by, the same in"
        " hotspot and client mode: the host name's first label and"
        " .local; null without a usable host name"
    )
    addresses: list[str] = Field(
        description="IPv4 and IPv6 addresses for a phone's browser,"
        " for when the .local name does not resolve; without loopback"
        " and link-local"
    )
    buttons: list[ButtonPin] = Field(
        description="The five arcade buttons in machine order, with the"
        " GPIO config.txt names for each"
    )
    config_txt: ConfigTxtState = Field(
        description="Whether /boot/firmware/config.txt was read, is"
        " missing, or exists but could not be read"
    )
    wlan: WlanInfo
    throttled: Throttled | None = Field(
        description="The Pi firmware's under-voltage and throttling flags,"
        " now and since boot; null where vcgencmd is missing or unreadable"
        " (not a Pi)"
    )


router = APIRouter(prefix="/api/system")


@router.get("")
async def get_system(request: Request) -> SystemInfo:
    """Version, host name, .local name, addresses, the WLAN mode, the
    buttons' pins and the firmware's under-voltage and throttling flags."""
    system: System = request.app.state.system
    boot_config: Path = request.app.state.boot_config

    def info() -> SystemInfo:
        buttons, config_txt = read_buttons(boot_config)
        host_name = socket.gethostname()
        return SystemInfo(
            version=system.version(),
            host_name=host_name,
            local_name=local_name(host_name),
            addresses=system.addresses(),
            buttons=buttons,
            config_txt=config_txt,
            wlan=WlanInfo.of(system.wlan()),
            throttled=Throttled.of(system.throttled()),
        )

    return await asyncio.to_thread(info)


# After the response, so the phone learns the action was taken before the
# connection drops.
@router.post("/shutdown", status_code=202)
async def shutdown(request: Request, tasks: BackgroundTasks) -> None:
    """Power the machine off once the answer is sent."""
    tasks.add_task(request.app.state.system.shutdown)


@router.post("/reboot", status_code=202)
async def reboot(request: Request, tasks: BackgroundTasks) -> None:
    """Restart the machine once the answer is sent."""
    tasks.add_task(request.app.state.system.reboot)
