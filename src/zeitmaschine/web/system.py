"""The machine the web service runs on: health probes and power actions.

Probes give None when they cannot read their value (another OS, no
vcgencmd), never an error. Tests use FakeSystem, so they never run
systemctl.
"""

import logging
import subprocess
import sys
from dataclasses import dataclass, field
from functools import cache
from importlib import metadata
from pathlib import Path
from typing import Protocol

logger = logging.getLogger(__name__)

_THERMAL_ZONE = Path("/sys/class/thermal/thermal_zone0/temp")
_UPTIME = Path("/proc/uptime")
_REPO = Path(__file__).resolve().parents[3]
_COMMAND_TIMEOUT_S = 5.0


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
        """From the Pi firmware; None where vcgencmd is missing."""
        output = _run(["vcgencmd", "get_throttled"])  # "throttled=0x50000"
        try:
            return int(output.split("=", 1)[1], 16) if output else None
        except (IndexError, ValueError):
            return None

    def uptime_s(self) -> float | None:
        """The first number in /proc/uptime."""
        try:
            return float(_UPTIME.read_text(encoding="ascii").split()[0])
        except (OSError, ValueError, IndexError):
            return None

    def version(self) -> str:
        """Read once, it does not change while the service runs."""
        return _version()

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
    if not sys.platform.startswith("linux"):
        logger.info("would run systemctl %s (not on Linux)", action)
        return
    logger.warning("systemctl %s", action)
    subprocess.run(["systemctl", action], check=True)
